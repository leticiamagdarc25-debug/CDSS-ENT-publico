"""
motor_ecnt.py — Motor de riesgo del CDSS (ECNT, EMP Paine)
==========================================================
Calcula, para cada paciente, la probabilidad de tener una Enfermedad Crónica No Transmisible
(HTA, DM, EPOC, ERC, cardiopatía isquémica, insuficiencia cardiaca o ACV) con el modelo de
regresión logística Elastic Net entrenado por `entrenar_modelo.py`.

El motor NO entrena nada: solo lee los parámetros guardados en `modelo_ecnt_<version>.json`
(intercepto, β, media μ y desviación σ de cada variable, cortes del semáforo) y aplica la fórmula:

    1. z = (x − μ) / σ                       (estandarizar con la media y DE del entrenamiento)
    2. logit = β₀ + Σ β·z + Σ β_categoría     (sumar la evidencia)
    3. p = 1 / (1 + e^(−logit))              (convertir a probabilidad 0–1)
    4. categoría = semáforo según p           (Leve / Moderado / Alto; cortes en el JSON)

No usa scikit-learn: es la fórmula escrita a mano, para que se pueda auditar línea por línea.

USO
    Un paciente de ejemplo:      python motor_ecnt.py --demo
    Una base completa (EMP):     python motor_ecnt.py "prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx"
    Elegir el modelo:            python motor_ecnt.py base.xlsx --modelo modelo_ecnt_extendido.json

    Desde Python:
        from motor_ecnt import Motor
        motor = Motor("modelo_ecnt_nucleo.json")
        motor.calcular({"edad": 52, "sexo": "Mujer", "pas": 138, "pad": 86,
                        "imc": 31.2, "cintura": 98, "glicemia": 112})

Autora: Leticia Rivera C. — Proyecto de Titulación, Ing. Civil Biomédica, U. de Valparaíso.
"""

import json
import math
import sys
from pathlib import Path

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)

# =============================================================================
# 1. LIMPIEZA DE LA BASE DEL EMP (la MISMA función se usa al entrenar y al calcular)
# =============================================================================
# Rangos fisiológicos aceptados. Fuera de ellos el valor es un centinela (0, 999) o un error
# de digitación, y se trata como dato faltante.
RANGOS = {"edad": (15, 64), "pas": (60, 260), "pad": (30, 160), "glicemia": (40, 600),
          "colesterol": (60, 500), "cintura": (45, 200), "imc": (12, 70), "audit": (0, 40)}

# Sexo: el modelo se entrenó con Hombre y Mujer. Las otras 3 categorías se aceptan (no se pierde al paciente)
# y el riesgo se calcula con la mitad del peso de "Mujer" (punto medio entre hombre y mujer), informando el rango.
#   Intersexual  : variaciones anatómicas o genitales que no se ajustan a la clasificación dicotómica
#   No informado : la persona decide no entregar el dato (también celdas vacías del registro)
#   Desconocido  : emergencia o paciente NN, sin posibilidad de determinar el sexo al ingreso
SEXOS_BINARIOS = ("Hombre", "Mujer")
SEXOS_OTROS = ("Intersexual", "No informado", "Desconocido")
SEXOS = SEXOS_BINARIOS + SEXOS_OTROS


def normalizar_sexo(v):
    """Lleva cualquier forma de escribir el sexo a una de las 5 categorías. Lo que no reconoce lo devuelve tal cual
    (el motor lo marcará como 'no reconocido'). 'M' es ambiguo (¿mujer o masculino?) y no se adivina."""
    if v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() in ("", "nan", "<NA>"):
        return "No informado"
    t = str(v).strip().lower()
    equivalencias = {"h": "Hombre", "hombre": "Hombre", "masculino": "Hombre",
                     "f": "Mujer", "mujer": "Mujer", "femenino": "Mujer",
                     "intersexual": "Intersexual", "intersex": "Intersexual", "i": "Intersexual",
                     "no informado": "No informado", "no informa": "No informado", "sin informacion": "No informado",
                     "sin información": "No informado", "no responde": "No informado",
                     "desconocido": "Desconocido", "desconocida": "Desconocido", "nn": "Desconocido"}
    return equivalencias.get(t, str(v).strip())


# Columna de la base del EMP que alimenta cada variable del motor
COLUMNAS_EMP = {"edad": "EDAD AL EMP", "pas": "21,- PRESIÓN ARTERIAL SISTÓLICA",
                "pad": "23,- PRESIÓN ARTERIAL DIASTÓLICA", "glicemia": "25,- RESULTADO GLICEMIA (MG/DL)",
                "colesterol": "34,- COLESTEROL TOTAL (MG/DL)", "cintura": "18,- CIRCUNFERENCIA CINTURA (CM)",
                "imc": "imc", "audit": "7,- PUNTAJE TOTAL (AUDIT)"}


def preparar_desde_emp(f):
    """Convierte la planilla del EMP (una fila por paciente) en las variables limpias del modelo.
    Recibe y devuelve un DataFrame de pandas. Las variables que el modelo no use se ignoran."""
    import numpy as np
    import pandas as pd

    def num(col, nombre):
        x = pd.to_numeric(f[col], errors="coerce")
        lo, hi = RANGOS[nombre]
        return x.where(x.between(lo, hi))          # centinela / aberrante -> NaN

    def si_no(col):
        return f[col].astype("string").str.strip().str.upper().map({"SI": "SI", "SÍ": "SI", "NO": "NO"})

    d = pd.DataFrame(index=f.index)
    if "ID" in f:
        d["id"] = f["ID"]
    for var, col in COLUMNAS_EMP.items():
        d[var] = num(col, var)
    # Imputación lógica: quien declara NO beber alcohol y no tiene AUDIT -> AUDIT = 0
    no_bebe = si_no("6.- ¿CONSUME BEBIDAS ALCOHÓLICAS?") == "NO"
    d["audit"] = d["audit"].where(~(d["audit"].isna() & no_bebe), 0)
    d["sexo"] = f["SEXO"].map(normalizar_sexo)
    d["fuma"] = si_no("8.- EMPA ¿USTED FUMA?")
    m = pd.concat([si_no(c) for c in ["9.- ¿SE HA SENTIDO CANSADO(A) O DECAIDO(A), CASI TODOS",
                                      "10.- ¿SE HA SENTIDO TRISTE, DEPRIMIDO(A) O PESIMISTA, C",
                                      "11.- ¿SIENTE QUE YA NO DISFRUTA O HA PERDIDO INTERÉS PO"]], axis=1)
    d["salud_mental"] = np.where(m.eq("SI").any(axis=1), "SI", np.where(m.notna().any(axis=1), "NO", "Sin dato"))
    d["tos"] = si_no("29.- ¿HA TENIDO TOS PRODUCTIVA POR MÁS DE 15 DÍAS?").fillna("Sin dato")
    esc = f["ESCOLARIDAD"].fillna("").str.lower()
    d["escolaridad"] = np.select(
        [esc.str.contains("incompleta") & esc.str.contains("básica"),
         esc.isin(["básica", "prebásica"]) | esc.str.contains("analfab|sin instr|cursando enseñanza básica"),
         esc.str.contains("media incompleta|cursando enseñanza media"), esc.isin(["", "no informado"])],
        ["Básica incompleta o menos", "Básica completa", "Media incompleta", "Sin dato"], default="Media o más")
    o = f["OCUPACION"].fillna("")
    d["ocupacion"] = np.select(
        [o.eq("Remunerado Dependiente"), o.eq("Remunerado Independiente"), o.eq("Dueña de casa"),
         o.isin(["Sin Ocupación", "Cesante", "Ninguno"]), o.eq("Estudiante")],
        ["Remunerado dependiente", "Remunerado independiente", "Dueña de casa", "Sin ocupación / cesante",
         "Estudiante"], default="Otra")
    c = f["ESTADO CIVIL"].fillna("")
    d["estado_civil"] = np.select(
        [c.eq("Soltero(a)"), c.isin(["Casado(a)", "Conviviente Civil"]),
         c.isin(["Separado(a)", "Divorciado(a)", "Viudo(a)"])],
        ["Soltero(a)", "Casado(a) / conviviente", "Separado/divorciado/viudo"], default="Desconocido")
    cv = f["CONVENIO"].fillna("")
    d["prevision"] = np.where(cv.isin(["Fonasa A", "Fonasa B", "Fonasa C"]), cv, "Fonasa D / Isapre / otra")
    d["nacionalidad"] = np.where(f["NACIONALIDAD"].eq("Chilena"), "Chilena", "Extranjera")
    e = f["ESTABLECIMIENTO"].astype(str)
    d["establecimiento"] = np.select(
        [e.str.contains("Moya"), e.str.contains("Miguel"), e.str.contains("Huelquen"), e.str.contains("Pintu"),
         e.str.contains("Chada"), e.str.contains("Abrantes")],
        ["CESFAM R. Moya", "CESFAM M. Á. Solar", "Posta Huelquén", "PSR Pintué", "Posta Chada", "Posta Abrantes"],
        default="PSR Rangue / otra")
    if "Desenlace" in f:
        d["desenlace"] = (f["Desenlace"].astype(str).str.strip().str.lower() == "si").astype(int)
    return d


# =============================================================================
# 2. EL MOTOR
# =============================================================================
class Motor:
    """Aplica un modelo guardado en JSON a uno o muchos pacientes."""

    def __init__(self, ruta_modelo=None):
        ruta = Path(ruta_modelo) if ruta_modelo else CARPETA / "modelo_ecnt_nucleo_social.json"
        if not ruta.is_absolute() and not ruta.exists():
            ruta = CARPETA / ruta
        self.ruta = ruta
        self.m = json.loads(ruta.read_text(encoding="utf-8"))
        self.numericas = self.m["numericas"]          # {var: {media, desv, beta, nombre, unidad}}
        self.categoricas = self.m["categoricas"]      # {var: {referencia, betas: {categoria: beta}, nombre}}
        self.variables = list(self.numericas) + list(self.categoricas)

    # ---- paso 0: revisar que el paciente tenga todo lo necesario
    def revisar(self, paciente):
        """Devuelve la lista de problemas (faltantes o fuera de rango). Lista vacía = se puede calcular."""
        problemas = []
        for var in self.numericas:
            x = paciente.get(var)
            if x is None or (isinstance(x, float) and math.isnan(x)):
                problemas.append(f"falta {var}")
                continue
            lo, hi = RANGOS[var]
            if not lo <= float(x) <= hi:
                problemas.append(f"{var} = {x} fuera de rango ({lo}-{hi})")
        for var in self.categoricas:
            x = paciente.get(var)
            if x is None or (isinstance(x, float) and math.isnan(x)):
                problemas.append(f"falta {var}")
            elif str(x) not in self.categoricas[var]["betas"] and str(x) != self.categoricas[var]["referencia"]:
                problemas.append(f"{var} = '{x}' no reconocido")
        return problemas

    # ---- pasos 1 a 4
    def calcular(self, paciente):
        """Calcula el riesgo de UN paciente (diccionario). Devuelve un diccionario con todo el detalle."""
        paciente = dict(paciente)
        if "sexo" in paciente:
            paciente["sexo"] = normalizar_sexo(paciente["sexo"])
        sexo_original = paciente.get("sexo")
        sexo_otro = "sexo" in self.categoricas and sexo_original in SEXOS_OTROS
        if sexo_otro:                      # para revisar el resto de los datos, se evalúa como categoría conocida
            paciente = dict(paciente, sexo=self.categoricas["sexo"]["referencia"])
        problemas = self.revisar(paciente)
        if problemas:
            return {"calculable": False, "motivo": "; ".join(problemas), "probabilidad": None,
                    "categoria": "No calculable", "logit": None, "aportes": [], "rango": None, "nota": ""}

        logit = self.m["intercepto"]
        aportes = []
        for var, p in self.numericas.items():                 # 1. estandarizar y 2. sumar
            z = (float(paciente[var]) - p["media"]) / p["desv"]
            aportes.append({"variable": p["nombre"], "valor": paciente[var], "z": z,
                            "beta": p["beta"], "aporte": p["beta"] * z})
        rango, nota = None, ""
        for var, p in self.categoricas.items():
            valor = str(paciente[var])
            beta = p["betas"].get(valor, 0.0)                  # categoría de referencia -> 0
            if var == "sexo" and sexo_otro:
                valor = sexo_original
                b_otro = next(iter(p["betas"].values()), 0.0)  # β de la otra categoría (Mujer)
                beta = b_otro / 2                              # punto medio entre hombre y mujer
            aportes.append({"variable": p["nombre"], "valor": valor, "z": None, "beta": beta, "aporte": beta})
        logit += sum(a["aporte"] for a in aportes)
        prob = 1 / (1 + math.exp(-logit))                      # 3. sigmoide
        if sexo_otro:                                          # rango: calculado como hombre y como mujer
            b_otro = next(iter(self.categoricas["sexo"]["betas"].values()), 0.0)
            extremos = sorted(1 / (1 + math.exp(-(logit + d))) for d in (-b_otro / 2, b_otro / 2))
            rango = extremos
            cats = {self.categoria(x) for x in extremos}
            nota = (f"Sexo '{sexo_original}': riesgo calculado en el punto medio entre hombre y mujer "
                    f"(rango {100 * extremos[0]:.1f}–{100 * extremos[1]:.1f} %)".replace(".", ",")
                    + (f"; la categoría podría ser {' o '.join(sorted(cats))}" if len(cats) > 1 else ""))
        aportes.sort(key=lambda a: abs(a["aporte"]), reverse=True)
        return {"calculable": True, "motivo": "", "logit": logit, "probabilidad": prob,
                "categoria": self.categoria(prob), "aportes": aportes, "rango": rango, "nota": nota}

    def categoria(self, prob):
        """4. Semáforo. Los cortes viven en el JSON para que el equipo clínico los ajuste sin tocar código."""
        c = self.m["cortes_semaforo"]
        if prob < c["moderado_desde"]:
            return "Leve"
        if prob < c["alto_desde"]:
            return "Moderado"
        return "Alto"

    def calcular_tabla(self, d):
        """Aplica el motor a cada fila de un DataFrame ya limpio. Agrega columnas de resultado."""
        import pandas as pd
        res = [self.calcular(fila) for fila in d[self.variables].to_dict("records")]
        out = d.copy()
        out["riesgo_%"] = [round(100 * r["probabilidad"], 1) if r["calculable"] else None for r in res]
        out["categoria"] = [r["categoria"] for r in res]
        out["logit"] = [r["logit"] for r in res]
        out["factores_que_mas_suben"] = [
            ", ".join([f"{a['variable']} ({a['aporte']:+.2f})" for a in r["aportes"] if a["aporte"] > 0.05][:3])
            if r["calculable"] else "" for r in res]
        out["motivo_no_calculable"] = [r["motivo"] for r in res]
        return out


def imprimir(r):
    if not r["calculable"]:
        print(f"No se puede calcular: {r['motivo']}")
        return
    print(f"logit = {r['logit']:+.4f}  ->  probabilidad = {100 * r['probabilidad']:.1f} %  ->  {r['categoria']}")
    print(f"{'variable':32s} {'valor':>14s} {'z':>7s} {'β':>8s} {'aporte β·z':>11s}")
    for a in r["aportes"]:
        z = f"{a['z']:+.2f}" if a["z"] is not None else "—"
        print(f"{a['variable']:32s} {str(a['valor']):>14s} {z:>7s} {a['beta']:+8.4f} {a['aporte']:+11.4f}")


# =============================================================================
# 3. USO DESDE LA TERMINAL
# =============================================================================
def main(argv):
    ruta_modelo = None
    if "--modelo" in argv:
        i = argv.index("--modelo")
        ruta_modelo = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    motor = Motor(ruta_modelo)
    print(f"Modelo: {motor.ruta.name} | variables: {', '.join(motor.variables)}")

    if not argv or argv[0] == "--demo":
        paciente = {"edad": 52, "sexo": "Mujer", "pas": 138, "pad": 86, "imc": 31.2, "cintura": 98,
                    "glicemia": 112, "colesterol": 215, "audit": 2, "fuma": "NO", "salud_mental": "NO",
                    "tos": "NO", "escolaridad": "Básica completa", "ocupacion": "Dueña de casa",
                    "estado_civil": "Casado(a) / conviviente", "prevision": "Fonasa B",
                    "nacionalidad": "Chilena", "establecimiento": "CESFAM M. Á. Solar"}
        print("\nPaciente de ejemplo: mujer de 52 años, PA 138/86, IMC 31,2, cintura 98 cm, glicemia 112\n")
        imprimir(motor.calcular(paciente))
        return

    import pandas as pd
    ruta = Path(argv[0])
    f = pd.read_excel(ruta) if ruta.suffix.lower() in (".xlsx", ".xls") else pd.read_csv(ruta)
    d = preparar_desde_emp(f)
    out = motor.calcular_tabla(d)
    ok = out["riesgo_%"].notna()
    print(f"\nPacientes: {len(out):,} | calculables: {ok.sum():,} ({ok.mean():.1%}) | "
          f"no calculables (falta un dato): {(~ok).sum():,}")
    print("\nRango del resultado (riesgo %):")
    print(out.loc[ok, "riesgo_%"].describe(percentiles=[.05, .25, .5, .75, .95]).round(1).to_string())
    resumen = out.groupby("categoria").size().rename("pacientes").to_frame()
    if "desenlace" in out:
        resumen["% con ECNT"] = (out.groupby("categoria")["desenlace"].mean() * 100).round(1)
    print("\nSemáforo:\n" + resumen.to_string())
    destino = ruta.with_name(ruta.stem + "_con_riesgo.xlsx")
    columnas = [c for c in ["id"] + motor.variables + ["riesgo_%", "categoria", "factores_que_mas_suben",
                                                       "motivo_no_calculable", "desenlace"] if c in out]
    out[columnas].to_excel(destino, index=False)
    print(f"\nResultado por paciente guardado en: {destino}")


if __name__ == "__main__":
    main(sys.argv[1:])
