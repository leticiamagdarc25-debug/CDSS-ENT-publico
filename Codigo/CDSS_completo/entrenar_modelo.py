"""
entrenar_modelo.py — Entrena el modelo Elastic Net y lo guarda como JSON para el motor del CDSS
=============================================================================================
Separa ENTRENAR (este archivo, se corre una vez) de USAR (motor_ecnt.py, se corre con cada paciente).

Entrena DOS versiones con los mismos pasos, para decidir con datos (observación del prof. Mora):
  · NÚCLEO (7 variables): edad, sexo, PAS, PAD, IMC, cintura, glicemia. Datos estándar del EMP.
  · EXTENDIDO (18 variables): núcleo + colesterol, AUDIT, tabaco, salud mental, tos y 6 determinantes sociales.

Cambios respecto de modelo_ecnt_paine.py, según la retroalimentación del prof. Mora (22-10-2026):
  1. SIN balanceo de clases (prevalencia 16 % = desbalance leve). Así las probabilidades quedan calibradas
     y el % que muestra el CDSS es un riesgo real. Se verifica con la calibración (paso 6).
  2. C y l1_ratio elegidos por validación cruzada de 5 particiones (antes estaban fijos).
  3. Se compara a los pacientes incluidos con los excluidos por datos faltantes (sesgo de selección).
  4. Se prueba si hay relaciones NO lineales (splines) que el modelo lineal esté perdiendo.
  5. Se compara el OR crudo y el ajustado de colesterol, alcohol y tabaco (¿por qué quedan cerca de 0?).

PASOS
  1. Cargar y limpiar (misma función que usa el motor: preparar_desde_emp)
  2. Casos completos + comparación incluidos vs excluidos
  3. Train 70 % / Test 30 % estratificado
  4. Estandarizar (μ y σ SOLO de Train) + Elastic Net con validación cruzada
  5. Discriminación en Test: AUC con IC 95 % (bootstrap), comparado con el score de Paine
  6. Calibración en Test: riesgo predicho vs observado, pendiente de calibración, Brier
  7. Guardar el modelo en JSON (lo que usa el motor)
  8. Verificar que el motor reproduce exactamente a scikit-learn
  9. Análisis para la defensa: no linealidad y OR crudo vs ajustado

USO
    pip install pandas numpy scikit-learn openpyxl
    python entrenar_modelo.py "prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx"

SALIDA (en la carpeta del script)
    modelo_ecnt_nucleo.json, modelo_ecnt_extendido.json   -> parámetros para motor_ecnt.py
    Resultados_motor/entrenamiento.xlsx                   -> todas las tablas
"""

import json
import re
import sys
import warnings
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression, LogisticRegressionCV
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, SplineTransformer, StandardScaler

from motor_ecnt import Motor, preparar_desde_emp

warnings.filterwarnings("ignore")

# =============================================================================
# 0. PARÁMETROS
# =============================================================================
SEMILLA = 2026
PROPORCION_TEST = 0.30
BALANCEAR = False                      # recomendación del prof. Mora: no balancear con 16 % de prevalencia
CS = np.logspace(-3, 1, 12)            # C = 1/λ que se prueban en la validación cruzada
L1_RATIOS = [0.2, 0.5, 0.8]            # mezcla LASSO/Ridge que se prueba
N_BOOT = 1000
# Semáforo PROVISORIO sobre la probabilidad. Criterio: < 10 % Leve; 10–30 % Moderado; ≥ 30 % Alto
# (≈ 2 veces la prevalencia). Lo define finalmente el equipo clínico mirando los resultados.
CORTES = {"moderado_desde": 0.10, "alto_desde": 0.30}

MODELOS = {
    "nucleo": {"numericas": ["edad", "pas", "pad", "imc", "cintura", "glicemia"], "categoricas": ["sexo"]},
    # Núcleo + determinantes sociales (pedido de Rodrigo, 23-10-2026): los datos sociales vienen del registro
    # administrativo y casi nunca faltan, así que NO se pierden pacientes respecto del núcleo.
    "nucleo_social": {"numericas": ["edad", "pas", "pad", "imc", "cintura", "glicemia"],
                      "categoricas": ["sexo", "escolaridad", "ocupacion", "estado_civil", "prevision",
                                      "nacionalidad", "establecimiento"]},
    # Para OTROS establecimientos (validación externa): igual al anterior pero SIN la variable establecimiento,
    # porque las categorías de territorio (Pintué, Huelquén, …) solo existen en Paine.
    "sin_territorio": {"numericas": ["edad", "pas", "pad", "imc", "cintura", "glicemia"],
                       "categoricas": ["sexo", "escolaridad", "ocupacion", "estado_civil", "prevision", "nacionalidad"]},
    "extendido": {"numericas": ["edad", "pas", "pad", "imc", "cintura", "glicemia", "colesterol", "audit"],
                  "categoricas": ["sexo", "fuma", "salud_mental", "tos", "escolaridad", "ocupacion",
                                  "estado_civil", "prevision", "nacionalidad", "establecimiento"]},
}
REFERENCIA = {"sexo": "Hombre", "fuma": "NO", "salud_mental": "NO", "tos": "NO", "escolaridad": "Media o más",
              "ocupacion": "Remunerado dependiente", "estado_civil": "Soltero(a)",
              "prevision": "Fonasa D / Isapre / otra", "nacionalidad": "Chilena", "establecimiento": "CESFAM R. Moya"}
NOMBRE = {"edad": "Edad", "pas": "PAS (mmHg)", "pad": "PAD (mmHg)", "imc": "IMC (kg/m²)", "cintura": "Cintura (cm)",
          "glicemia": "Glicemia (mg/dL)", "colesterol": "Colesterol total (mg/dL)", "audit": "AUDIT (puntos)",
          "sexo": "Sexo", "fuma": "Fuma", "salud_mental": "Alerta salud mental", "tos": "Tos > 15 días",
          "escolaridad": "Escolaridad", "ocupacion": "Ocupación", "estado_civil": "Estado civil",
          "prevision": "Previsión", "nacionalidad": "Nacionalidad", "establecimiento": "Establecimiento"}
UNIDAD = {"edad": 10, "pas": 10, "pad": 10, "imc": 5, "cintura": 10, "glicemia": 10, "colesterol": 20, "audit": 5}

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
SALIDA = CARPETA / "Resultados_motor"
TABLAS = {}


def titulo(t):
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def version_sklearn():
    return tuple(int(x) for x in re.findall(r"\d+", sklearn.__version__)[:2])


def preprocesador(num, cat):
    return ColumnTransformer([("num", StandardScaler(), num),
                              ("cat", OneHotEncoder(drop=[REFERENCIA[c] for c in cat], handle_unknown="ignore",
                                                    sparse_output=False), cat)])


def elastic_net_cv():
    extra = {} if version_sklearn() >= (1, 8) else {"penalty": "elasticnet"}
    return LogisticRegressionCV(Cs=CS, l1_ratios=L1_RATIOS, solver="saga", scoring="roc_auc", max_iter=10000,
                                cv=StratifiedKFold(5, shuffle=True, random_state=SEMILLA), n_jobs=-1,
                                class_weight="balanced" if BALANCEAR else None, random_state=SEMILLA, **extra)


def ic_auc(y, s, rng):
    y, s = np.asarray(y), np.asarray(s)
    v = []
    for _ in range(N_BOOT):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() != y[i].max():
            v.append(roc_auc_score(y[i], s[i]))
    return np.percentile(v, 2.5), np.percentile(v, 97.5)


def score_paine(f):
    """Score aditivo 0-24 (Tabla 3 de Jiménez et al.) con PAS>130 / PAD>80, solo como comparación."""
    pas = pd.to_numeric(f["21,- PRESIÓN ARTERIAL SISTÓLICA"], errors="coerce")
    pad = pd.to_numeric(f["23,- PRESIÓN ARTERIAL DIASTÓLICA"], errors="coerce")
    col = pd.to_numeric(f["34,- COLESTEROL TOTAL (MG/DL)"], errors="coerce").where(lambda s: s.between(80, 500))
    ed, esc = f["EDAD AL EMP"], f["ESCOLARIDAD"].fillna("").str.strip().str.lower()
    ocu, civ, est = f["OCUPACION"].fillna(""), f["ESTADO CIVIL"].fillna(""), f["ESTABLECIMIENTO"].fillna("")
    s = ((f["Riesgo Perimetro cintura (H>=90 y M>=80)"] == "Riesgo") * 4 + pas.between(130.01, 260) * 3
         + pad.between(80.01, 160) * 3 + col.between(200, 239) + (col >= 240) + ed.between(40, 49)
         + ed.between(50, 59) * 3 + (f["SEXO"] == "Mujer") * 2 + (civ == "Casado(a)") + (civ == "Viudo(a)")
         + (f["NACIONALIDAD"] == "Chilena") + (ocu == "Dueña de casa") * 2 + (ocu == "Remunerado Independiente")
         + (esc == "básica") + esc.isin(["enseñanza media incompleta", "cursando enseñanza media"])
         + (esc == "enseñanza básica incompleta") + (f["CONVENIO"] == "Fonasa B")
         + (pd.to_numeric(f["PRAIS"], errors="coerce").fillna(0) == 1)
         + est.str.contains("Miguel") + est.str.contains("Abrantes") + est.str.contains("Pintu"))
    return s.astype(int)


# =============================================================================
# Entrenamiento de UNA versión del modelo
# =============================================================================
def entrenar(nombre, cfg, d, rng):
    num, cat = cfg["numericas"], cfg["categoricas"]
    titulo(f"MODELO {nombre.upper()} — {len(num) + len(cat)} variables: {', '.join(num + cat)}")

    # ---- 2. casos completos e incluidos vs excluidos
    completos = d.dropna(subset=num + cat)
    excl = d.drop(completos.index)
    filas = []
    for g, df in [("Incluidos", completos), ("Excluidos (falta algún dato)", excl)]:
        filas.append({"Grupo": g, "n": len(df), "% del total": len(df) / len(d), "Edad media": df["edad"].mean(),
                      "% mujeres": (df["sexo"] == "Mujer").mean(), "% con ECNT": df["desenlace"].mean(),
                      **{f"% {e}": (df["establecimiento"] == e).mean() for e in sorted(d["establecimiento"].unique())}})
    tsel = pd.DataFrame(filas)
    print("PASO 2. ¿Los excluidos son distintos de los incluidos?")
    print(tsel.iloc[:, :6].round(3).to_string(index=False))
    falt = d[num + cat].isna().sum().sort_values(ascending=False)
    print("Faltantes por variable: " + ", ".join(f"{k} {v:,}" for k, v in falt.items() if v))
    TABLAS[f"{nombre}_2_incluidos_vs_excl"] = tsel

    # ---- 3. train / test
    X, y = completos[num + cat], completos["desenlace"]
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=PROPORCION_TEST, stratify=y, random_state=SEMILLA)
    print(f"\nPASO 3. Train {len(y_tr):,} ({y_tr.mean():.1%} ECNT) | Test {len(y_te):,} ({y_te.mean():.1%} ECNT)")

    # ---- 4. estandarizar + Elastic Net con CV
    modelo = Pipeline([("pre", preprocesador(num, cat)), ("lr", elastic_net_cv())]).fit(X_tr, y_tr)
    lr, pre = modelo.named_steps["lr"], modelo.named_steps["pre"]
    C, l1 = float(np.ravel(lr.C_)[0]), float(np.ravel(lr.l1_ratio_)[0])
    beta, b0 = lr.coef_[0], float(lr.intercept_[0])
    sc = pre.named_transformers_["num"]
    nombres = [n.split("__", 1)[1] for n in pre.get_feature_names_out()]
    print(f"\nPASO 4. Validación cruzada eligió C = {C:.4f} (λ = {1 / C:.2f}) y l1_ratio = {l1}")
    print(f"Intercepto β₀ = {b0:.4f}  (logit de un paciente con valores promedio y en las categorías de referencia)")
    tb = []
    for j, n in enumerate(nombres):
        if n in num:
            k = num.index(n)
            tb.append({"Variable": NOMBRE[n], "β (por 1 DE)": beta[j], "OR por 1 DE": np.exp(beta[j]),
                       "1 DE =": round(sc.scale_[k], 1), "media μ": round(sc.mean_[k], 1),
                       "OR por unidad clínica": f"{np.exp(beta[j] / sc.scale_[k] * UNIDAD[n]):.2f} por +{UNIDAD[n]}"})
        else:
            var = next(v for v in cat if n.startswith(v + "_"))
            catg = n[len(var) + 1:]
            tb.append({"Variable": f"{NOMBRE[var]}: {catg} (vs {REFERENCIA[var]})", "β (por 1 DE)": beta[j],
                       "OR por 1 DE": np.exp(beta[j]), "1 DE =": "", "media μ": "", "OR por unidad clínica": "vs referencia"})
    tb = pd.DataFrame(tb).sort_values("β (por 1 DE)", key=np.abs, ascending=False)
    print(tb.round(3).to_string(index=False))
    print(f"Variables con β = 0 (eliminadas por el LASSO): {int((np.abs(beta) < 1e-8).sum())} de {len(beta)}")
    TABLAS[f"{nombre}_4_coeficientes"] = tb

    # ---- 5. discriminación
    p_te, p_tr = modelo.predict_proba(X_te)[:, 1], modelo.predict_proba(X_tr)[:, 1]
    auc_te, auc_tr = roc_auc_score(y_te, p_te), roc_auc_score(y_tr, p_tr)
    lo, hi = ic_auc(y_te, p_te, rng)
    sp = d.loc[X_te.index, "score_paine"]
    slo, shi = ic_auc(y_te, sp, rng)
    print(f"\nPASO 5. AUC Test = {auc_te:.3f} (IC 95 % {lo:.3f}–{hi:.3f}) | AUC Train = {auc_tr:.3f} "
          f"| brecha = {auc_tr - auc_te:+.3f}")
    print(f"        Score de Paine en los MISMOS pacientes de Test: AUC {roc_auc_score(y_te, sp):.3f} "
          f"(IC 95 % {slo:.3f}–{shi:.3f})")

    # ---- 6. calibración
    logit_te = np.log(p_te / (1 - p_te))
    pend = LogisticRegression(C=np.inf if version_sklearn() >= (1, 8) else 1e12, max_iter=1000).fit(
        logit_te.reshape(-1, 1), y_te).coef_[0][0]
    cal = pd.DataFrame({"p": p_te, "y": y_te.values})
    cal["decil"] = pd.qcut(cal["p"], 10, labels=False, duplicates="drop") + 1
    tcal = cal.groupby("decil").agg(n=("y", "size"), riesgo_predicho=("p", "mean"),
                                    riesgo_observado=("y", "mean")).reset_index()
    brier = brier_score_loss(y_te, p_te)
    print(f"\nPASO 6. Riesgo medio predicho {p_te.mean():.3f} vs observado {y_te.mean():.3f} | "
          f"pendiente de calibración {pend:.2f} (ideal 1) | Brier {brier:.3f}")
    print(tcal.round(3).to_string(index=False))
    TABLAS[f"{nombre}_6_calibracion"] = tcal

    # Semáforo provisorio en Test
    cat_te = pd.cut(p_te, [-1, CORTES["moderado_desde"], CORTES["alto_desde"], 2], right=False,
                    labels=["Leve", "Moderado", "Alto"])
    tsem = pd.DataFrame({"pacientes": pd.Series(cat_te).value_counts().sort_index(),
                         "% de pacientes": pd.Series(cat_te).value_counts(normalize=True).sort_index(),
                         "% con ECNT": y_te.groupby(cat_te, observed=False).mean().values,
                         "% de los casos captados": y_te.groupby(cat_te, observed=False).sum().values / y_te.sum()})
    print("\nSemáforo provisorio (Test):\n" + tsem.round(3).to_string())
    TABLAS[f"{nombre}_6_semaforo"] = tsem.reset_index().rename(columns={"index": "categoría"})

    # ---- 7. guardar JSON
    js = {"modelo": f"Elastic Net ECNT Paine — {nombre}", "fecha_entrenamiento": str(date.today()),
          "datos": {"n_train": int(len(y_tr)), "n_test": int(len(y_te)), "prevalencia_train": float(y_tr.mean())},
          "hiperparametros": {"C": C, "lambda": 1 / C, "l1_ratio": l1, "balanceo": BALANCEAR, "semilla": SEMILLA},
          "metricas_test": {"auc": auc_te, "auc_ic95": [lo, hi], "auc_train": auc_tr, "brier": brier,
                            "pendiente_calibracion": pend, "auc_score_paine": roc_auc_score(y_te, sp)},
          "intercepto": b0, "cortes_semaforo": CORTES, "numericas": {}, "categoricas": {}}
    for j, n in enumerate(nombres):
        if n in num:
            k = num.index(n)
            js["numericas"][n] = {"nombre": NOMBRE[n], "media": float(sc.mean_[k]), "desv": float(sc.scale_[k]),
                                  "beta": float(beta[j])}
    for v in cat:
        js["categoricas"][v] = {"nombre": NOMBRE[v], "referencia": REFERENCIA[v], "betas": {
            n[len(v) + 1:]: float(beta[j]) for j, n in enumerate(nombres) if n.startswith(v + "_")}}
    ruta = CARPETA / f"modelo_ecnt_{nombre}.json"
    ruta.write_text(json.dumps(js, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 8. verificar el motor
    motor = Motor(ruta)
    p_motor = np.array([motor.calcular(r)["probabilidad"] for r in X_te.to_dict("records")])
    dif = np.abs(p_motor - p_te).max()
    print(f"\nPASO 7-8. Modelo guardado en {ruta.name}. Verificación del motor en {len(p_te):,} pacientes de Test: "
          f"diferencia máxima con scikit-learn = {dif:.2e} -> {'OK' if dif < 1e-9 else 'REVISAR'}")

    return {"Modelo": nombre, "Variables": len(num) + len(cat), "n analizados": len(completos),
            "% de la cohorte": len(completos) / len(d), "AUC Test": auc_te, "IC95 %": f"{lo:.3f}–{hi:.3f}",
            "AUC Train": auc_tr, "AUC score Paine (mismo Test)": roc_auc_score(y_te, sp),
            "Brier": brier, "Pendiente calibración": pend, "C": C, "l1_ratio": l1,
            "β = 0": int((np.abs(beta) < 1e-8).sum()), "Motor = sklearn": dif < 1e-9}, X_tr, y_tr


# =============================================================================
# 9. Análisis para la defensa (preguntas críticas del prof. Mora)
# =============================================================================
def no_linealidad(X_tr, y_tr, num, cat):
    """¿Ganamos algo si dejamos que edad, IMC, glicemia, etc. tengan efecto curvo (splines)?"""
    cv = StratifiedKFold(5, shuffle=True, random_state=SEMILLA)
    lineal = Pipeline([("pre", preprocesador(num, cat)), ("lr", LogisticRegression(max_iter=5000))])
    curvo = Pipeline([("pre", ColumnTransformer([
        ("spl", Pipeline([("z", StandardScaler()), ("s", SplineTransformer(n_knots=4, degree=3))]), num),
        ("cat", OneHotEncoder(drop=[REFERENCIA[c] for c in cat], handle_unknown="ignore", sparse_output=False), cat)])),
        ("lr", LogisticRegression(max_iter=5000))])
    a = cross_val_score(lineal, X_tr, y_tr, cv=cv, scoring="roc_auc")
    b = cross_val_score(curvo, X_tr, y_tr, cv=cv, scoring="roc_auc")
    t = pd.DataFrame({"Especificación": ["Lineal en el logit (modelo actual)", "Splines cúbicos (efectos curvos)"],
                      "AUC CV media": [a.mean(), b.mean()], "AUC CV DE": [a.std(), b.std()]})
    print("\nPASO 9a. ¿Hay relaciones no lineales que el modelo pierde?")
    print(t.round(4).to_string(index=False))
    print(f"Diferencia: {b.mean() - a.mean():+.4f}")
    return t


def crudo_vs_ajustado(d):
    """OR crudo (variable sola) vs ajustado por edad y sexo, para colesterol, alcohol y tabaco."""
    base = d.dropna(subset=["colesterol", "audit", "fuma", "edad", "sexo"])
    y = base["desenlace"]
    filas = []
    for var, x in [("Colesterol +20 mg/dL", base["colesterol"] / 20), ("AUDIT +5 puntos", base["audit"] / 5),
                   ("Fuma (SI vs NO)", (base["fuma"] == "SI").astype(float))]:
        crudo = LogisticRegression(max_iter=1000).fit(x.to_frame(), y).coef_[0][0]
        Xa = pd.DataFrame({"x": x, "edad": base["edad"] / 10, "mujer": (base["sexo"] == "Mujer").astype(float)})
        ajust = LogisticRegression(max_iter=1000).fit(Xa, y).coef_[0][0]
        filas.append({"Variable": var, "OR crudo": np.exp(crudo), "OR ajustado por edad y sexo": np.exp(ajust)})
    t = pd.DataFrame(filas)
    print("\nPASO 9b. ¿Por qué colesterol, alcohol y tabaco pesan poco?")
    print(t.round(3).to_string(index=False))
    return t


# =============================================================================
def main(ruta):
    SALIDA.mkdir(exist_ok=True)
    rng = np.random.default_rng(SEMILLA)
    titulo("PASO 1. CARGA Y LIMPIEZA")
    f = pd.read_excel(ruta)
    d = preparar_desde_emp(f)
    d = d[d["sexo"].isin(["Hombre", "Mujer"])]   # el modelo se entrena solo con sexo registrado como hombre o mujer
    d["score_paine"] = score_paine(f)
    print(f"Pacientes en la base: {len(d):,} | con ECNT: {d['desenlace'].sum():,} ({d['desenlace'].mean():.1%})")

    resumen, guardado = [], {}
    for nombre, cfg in MODELOS.items():
        fila, X_tr, y_tr = entrenar(nombre, cfg, d, rng)
        resumen.append(fila)
        guardado[nombre] = (X_tr, y_tr)

    titulo("PASO 9. ANÁLISIS PARA LA DEFENSA")
    X_tr, y_tr = guardado["nucleo"]
    TABLAS["9a_no_linealidad_nucleo"] = no_linealidad(X_tr, y_tr, MODELOS["nucleo"]["numericas"],
                                                      MODELOS["nucleo"]["categoricas"])
    TABLAS["9b_crudo_vs_ajustado"] = crudo_vs_ajustado(d)

    titulo("RESUMEN DE LOS MODELOS")
    tr = pd.DataFrame(resumen)
    print(tr.round(3).to_string(index=False))
    TABLAS["0_resumen"] = tr
    with pd.ExcelWriter(SALIDA / "entrenamiento.xlsx") as w:
        for k in sorted(TABLAS):
            TABLAS[k].to_excel(w, sheet_name=k[:31], index=False)
    print(f"\nTablas en {SALIDA / 'entrenamiento.xlsx'}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(sys.argv[1])
    else:
        cand = sorted(p for p in CARPETA.parent.rglob("*riesgo TESIS*.xlsx") if not p.name.startswith("~$"))
        if not cand:
            sys.exit('Uso: python entrenar_modelo.py "prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx"')
        main(str(cand[0]))
