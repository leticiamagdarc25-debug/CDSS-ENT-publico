"""
cargar_establecimiento.py — Carga datos de OTROS establecimientos y prueba el modelo con ellos
=============================================================================================
Sirve para dos cosas:
  1. Crear la PLANTILLA estándar que debe llenar cualquier establecimiento (formato único de carga):
         python cargar_establecimiento.py --plantilla
     -> crea "plantilla_carga_EMP.xlsx" (hojas: Instrucciones, Establecimiento, Datos, Diccionario)

  2. Cargar una plantilla llena a la base de datos y evaluar el modelo con esos pacientes:
         python cargar_establecimiento.py "plantilla_CESFAM_X.xlsx"
     Pasos:
       a) Lee la hoja "Establecimiento" y la registra en la tabla establecimientos.
       b) Valida fila por fila la hoja "Datos" (obligatorios, rangos, valores permitidos, que no haya RUT).
       c) Carga las filas válidas (pacientes, examenes_emp, diagnosticos_ecnt).
       d) Calcula el riesgo con el modelo "sin_territorio" (no usa la variable establecimiento, que solo
          existe para Paine).
       e) Si la plantilla trae diagnósticos de ECNT, hace la VALIDACIÓN EXTERNA: AUC, calibración y semáforo.
       f) Guarda dos reportes: errores_carga_<código>.xlsx y validacion_externa_<código>.xlsx

Requisito: haber corrido antes cargar_bd.py (crea cdss_ecnt.db). Si no existe, se crea vacía.
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from motor_ecnt import Motor

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
BD = DATOS / "cdss_ecnt.db"
MODELO_EXTERNO = "sin_territorio"

# -----------------------------------------------------------------------------
# DEFINICIÓN DEL FORMATO DE CARGA (una sola fuente de verdad: plantilla + validación + diccionario)
#  campo, obligatoriedad, tipo, unidad, rango o valores permitidos, descripción
#  obligatoriedad: "Sí" (sin esto la fila se rechaza) · "Modelo" (sin esto no se puede calcular el riesgo)
#                  · "Opcional"
# -----------------------------------------------------------------------------
SINO = ["SI", "NO"]
CAMPOS = [
    ("id_paciente", "Sí", "texto", "", None, "Código ANÓNIMO del paciente en su establecimiento. NUNCA el RUT ni el nombre."),
    ("fecha_emp", "Sí", "fecha", "", None, "Fecha del examen preventivo (dd-mm-aaaa)."),
    ("edad", "Sí", "num", "años", (15, 64), "Edad al momento del EMP. El modelo solo sirve para 15 a 64 años."),
    ("sexo", "Sí", "cat", "", ["Hombre", "Mujer", "Intersexual", "No informado", "Desconocido"],
     "Sexo registrado. Intersexual: variaciones anatómicas que no se ajustan a la clasificación dicotómica; "
     "No informado: la persona no entrega el dato; Desconocido: emergencia o paciente NN."),
    ("pas", "Modelo", "num", "mmHg", (60, 260), "Presión arterial sistólica."),
    ("pad", "Modelo", "num", "mmHg", (30, 160), "Presión arterial diastólica."),
    ("peso", "Opcional", "num", "kg", (30, 250), "Se usa para calcular el IMC si la columna imc viene vacía."),
    ("talla", "Opcional", "num", "cm", (120, 220), "En centímetros (si viene en metros, se convierte)."),
    ("imc", "Modelo", "num", "kg/m²", (12, 70), "Índice de masa corporal. Si falta, se calcula con peso y talla."),
    ("cintura", "Modelo", "num", "cm", (45, 200), "Circunferencia de cintura."),
    ("glicemia", "Modelo", "num", "mg/dL", (40, 600), "Glicemia en ayunas."),
    ("colesterol", "Opcional", "num", "mg/dL", (60, 500), "Colesterol total."),
    ("fuma", "Opcional", "cat", "", SINO, "¿Fuma actualmente?"),
    ("audit", "Opcional", "num", "puntos", (0, 40), "Puntaje AUDIT (alcohol). 0 si no bebe."),
    ("escolaridad", "Modelo", "cat", "",
     ["Básica incompleta o menos", "Básica completa", "Media incompleta", "Media o más", "Sin dato"],
     "Nivel educacional. Vacío = 'Sin dato'."),
    ("ocupacion", "Modelo", "cat", "",
     ["Remunerado dependiente", "Remunerado independiente", "Dueña de casa", "Sin ocupación / cesante",
      "Estudiante", "Otra"], "Ocupación. Vacío = 'Otra'."),
    ("estado_civil", "Modelo", "cat", "",
     ["Soltero(a)", "Casado(a) / conviviente", "Separado/divorciado/viudo", "Desconocido"],
     "Estado civil. Vacío = 'Desconocido'."),
    ("prevision", "Modelo", "cat", "", ["Fonasa A", "Fonasa B", "Fonasa C", "Fonasa D / Isapre / otra"],
     "Previsión de salud."),
    ("nacionalidad", "Modelo", "cat", "", ["Chilena", "Extranjera"], "Nacionalidad."),
    ("dx_hta", "Opcional", "cat", "", SINO, "¿Tiene hipertensión arterial registrada? (para validar el modelo)"),
    ("dx_dm", "Opcional", "cat", "", SINO, "¿Tiene diabetes mellitus registrada?"),
    ("dx_epoc", "Opcional", "cat", "", SINO, "¿Tiene EPOC registrada?"),
    ("dx_erc", "Opcional", "cat", "", SINO, "¿Tiene enfermedad renal crónica registrada?"),
    ("dx_cardiopatia_isquemica", "Opcional", "cat", "", SINO, "¿Tiene cardiopatía isquémica / IAM registrado?"),
    ("dx_insuficiencia_cardiaca", "Opcional", "cat", "", SINO, "¿Tiene insuficiencia cardiaca registrada?"),
    ("dx_acv", "Opcional", "cat", "", SINO, "¿Tiene enfermedad cerebrovascular (ACV) registrada?"),
]
DX = {"dx_hta": "HTA", "dx_dm": "DM", "dx_epoc": "EPOC", "dx_erc": "ERC",
      "dx_cardiopatia_isquemica": "Cardiopatía isquémica", "dx_insuficiencia_cardiaca": "Insuficiencia cardiaca",
      "dx_acv": "Enfermedad cerebrovascular"}
POR_DEFECTO = {"sexo": "No informado", "escolaridad": "Sin dato", "ocupacion": "Otra", "estado_civil": "Desconocido"}
FICHA = [("codigo", "Código DEIS o código corto sin espacios (ej. 109310 o CESFAM-LITRE)"),
         ("nombre", "Nombre del establecimiento"), ("comuna", "Comuna"), ("region", "Región"),
         ("tipo", "CESFAM / CECOSF / Posta / PSR / Hospital / Otro"), ("ruralidad", "Urbano / Rural / Mixto"),
         ("responsable_datos", "Nombre y cargo de quien entrega los datos"),
         ("fecha_extraccion", "Fecha en que se extrajeron los datos (dd-mm-aaaa)")]
PARECE_RUT = re.compile(r"^\s*\d{1,2}\.?\d{3}\.?\d{3}\s*-\s*[\dkK]\s*$")


# =============================================================================
# 1. PLANTILLA
# =============================================================================
def crear_plantilla(destino):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    azul, blanco = PatternFill("solid", fgColor="1F4E78"), Font(bold=True, color="FFFFFF")
    color = {"Sí": "C00000", "Modelo": "BF8F00", "Opcional": "548235"}
    wb = Workbook()

    ws = wb.active
    ws.title = "Instrucciones"
    texto = [
        ("Plantilla estándar de carga de datos del EMP — CDSS de riesgo de ECNT", True),
        ("Proyecto de Titulación, Leticia Rivera C. — Ing. Civil Biomédica, U. de Valparaíso.", False),
        ("", False),
        ("1. Complete la hoja 'Establecimiento' (una sola vez por archivo).", False),
        ("2. Complete la hoja 'Datos': UNA FILA POR EXAMEN PREVENTIVO (EMP). Un paciente puede tener varias filas con fechas distintas.", False),
        ("3. No borre ni cambie el nombre de las columnas. Use las listas desplegables donde existan.", False),
        ("4. PRIVACIDAD: id_paciente debe ser un código anónimo. No incluya RUT, nombres, direcciones ni teléfonos.", True),
        ("5. Valores no medidos: deje la celda VACÍA (no escriba 0, 999 ni 'NA').", False),
        ("", False),
        ("Colores del encabezado en la hoja 'Datos':", True),
        ("   ROJO = obligatorio: sin este dato la fila se rechaza.", False),
        ("   AMARILLO = lo necesita el modelo: sin él la fila se carga, pero no se puede calcular el riesgo.", False),
        ("   VERDE = opcional. Las columnas dx_* (diagnósticos) permiten VALIDAR el modelo en su población: si las tiene, complételas.", False),
        ("", False),
        ("Las 3 primeras filas de 'Datos' son EJEMPLOS ficticios: bórrelas antes de enviar.", True),
        ("El detalle de cada columna (unidad, rango, valores permitidos) está en la hoja 'Diccionario'.", False),
    ]
    for i, (t, b) in enumerate(texto, 1):
        ws.cell(i, 1, t).font = Font(bold=b, size=14 if i == 1 else 11)
    ws.column_dimensions["A"].width = 125

    ws = wb.create_sheet("Establecimiento")
    ws.append(["campo", "valor", "ayuda"])
    for c in ws[1]:
        c.fill, c.font = azul, blanco
    for k, ayuda in FICHA:
        ws.append([k, "", ayuda])
    for col, w in zip("ABC", (20, 40, 70)):
        ws.column_dimensions[col].width = w
    dv = DataValidation(type="list", formula1='"CESFAM,CECOSF,Posta,PSR,Hospital,Otro"', allow_blank=True)
    ws.add_data_validation(dv); dv.add("B6")
    dv = DataValidation(type="list", formula1='"Urbano,Rural,Mixto"', allow_blank=True)
    ws.add_data_validation(dv); dv.add("B7")

    ws = wb.create_sheet("Datos")
    for j, (campo, obl, tipo, unidad, val, desc) in enumerate(CAMPOS, 1):
        c = ws.cell(1, j, campo)
        c.font, c.fill = blanco, PatternFill("solid", fgColor=color[obl])
        c.alignment = Alignment(text_rotation=0, wrap_text=True, horizontal="center")
        ws.column_dimensions[get_column_letter(j)].width = max(12, min(26, len(campo) + 4))
        letra = get_column_letter(j)
        if tipo == "cat":
            hoja_lista = ",".join(val)
            if len(hoja_lista) < 250:
                dv = DataValidation(type="list", formula1=f'"{hoja_lista}"', allow_blank=True,
                                    error="Elija un valor de la lista", showErrorMessage=True)
                ws.add_data_validation(dv); dv.add(f"{letra}2:{letra}5000")
        elif tipo == "num":
            dv = DataValidation(type="decimal", operator="between", formula1=str(val[0]), formula2=str(val[1]),
                                allow_blank=True, error=f"Rango permitido: {val[0]}–{val[1]} {unidad}",
                                showErrorMessage=True)
            ws.add_data_validation(dv); dv.add(f"{letra}2:{letra}5000")
    ejemplos = [
        ["P0001", "15-03-2025", 52, "Mujer", 138, 86, 72, 157, "", 98, 112, 215, "NO", 2, "Básica completa",
         "Dueña de casa", "Casado(a) / conviviente", "Fonasa B", "Chilena", "NO", "NO", "NO", "NO", "NO", "NO", "NO"],
        ["P0002", "02-04-2025", 34, "Hombre", 122, 78, "", "", 26.1, 92, 95, "", "SI", 6, "Media o más",
         "Remunerado dependiente", "Soltero(a)", "Fonasa C", "Chilena", "", "", "", "", "", "", ""],
        ["P0003", "20-05-2025", 61, "Hombre", 152, 94, 88, 170, "", 104, 131, 240, "NO", 0,
         "Básica incompleta o menos", "Sin ocupación / cesante", "Separado/divorciado/viudo", "Fonasa A",
         "Extranjera", "SI", "SI", "NO", "NO", "NO", "NO", "NO"],
    ]
    for fila in ejemplos:
        ws.append(fila)
    ws.freeze_panes = "B2"

    ws = wb.create_sheet("Diccionario")
    ws.append(["Columna", "Obligatoriedad", "Tipo", "Unidad", "Rango / valores permitidos", "Descripción"])
    for c in ws[1]:
        c.fill, c.font = azul, blanco
    for campo, obl, tipo, unidad, val, desc in CAMPOS:
        permitido = "" if val is None else (f"{val[0]} – {val[1]}" if tipo == "num" else " / ".join(val))
        ws.append([campo, {"Sí": "Obligatorio", "Modelo": "Lo necesita el modelo"}.get(obl, "Opcional"),
                   {"num": "Número", "cat": "Lista", "fecha": "Fecha", "texto": "Texto"}[tipo], unidad, permitido, desc])
    for col, w in zip("ABCDEF", (26, 22, 10, 10, 60, 70)):
        ws.column_dimensions[col].width = w
    wb.save(destino)
    print(f"Plantilla creada: {destino}")


# =============================================================================
# 2. VALIDACIÓN Y CARGA
# =============================================================================
def leer_ficha(ruta):
    ficha = pd.read_excel(ruta, sheet_name="Establecimiento").set_index("campo")["valor"].to_dict()
    ficha = {k: (None if pd.isna(v) or str(v).strip() == "" else str(v).strip()) for k, v in ficha.items()}
    faltan = [k for k in ("codigo", "nombre", "comuna") if not ficha.get(k)]
    if faltan:
        sys.exit(f"[ERROR] En la hoja 'Establecimiento' faltan: {', '.join(faltan)}")
    ficha["codigo"] = re.sub(r"\s+", "-", ficha["codigo"]).upper()
    tipo = (ficha.get("tipo") or "Otro")
    ficha["tipo"] = "Posta / PSR" if tipo in ("Posta", "PSR") else tipo
    return ficha


def validar(df):
    """Devuelve (DataFrame limpio, lista de errores). Cada error: fila_excel, campo, valor, problema, gravedad."""
    err = []
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    faltan_col = [c for c, *_ in CAMPOS if c not in df.columns]
    if faltan_col:
        sys.exit(f"[ERROR] A la hoja 'Datos' le faltan columnas: {', '.join(faltan_col)}. Use la plantilla sin modificarla.")
    df = df.dropna(how="all")
    df["fila_excel"] = df.index + 2
    rechazar = pd.Series(False, index=df.index)

    def e(i, campo, valor, problema, grav):
        err.append({"fila_excel": int(df.at[i, "fila_excel"]), "campo": campo, "valor": None if pd.isna(valor) else str(valor),
                    "problema": problema, "gravedad": grav})

    # talla en metros -> cm; IMC desde peso y talla
    talla = pd.to_numeric(df["talla"], errors="coerce")
    df["talla"] = talla.where(~talla.between(1.2, 2.2), talla * 100)
    for campo, obl, tipo, unidad, val, desc in CAMPOS:
        col = df[campo]
        for i, v in col.items():
            vacio = pd.isna(v) or str(v).strip() == ""
            if vacio:
                if campo in POR_DEFECTO:
                    df.at[i, campo] = POR_DEFECTO[campo]
                elif obl == "Sí":
                    e(i, campo, v, "dato obligatorio vacío", "rechazo"); rechazar[i] = True
                continue
            if tipo == "num":
                x = pd.to_numeric(v, errors="coerce")
                if pd.isna(x):
                    e(i, campo, v, "no es un número", "rechazo" if obl == "Sí" else "advertencia")
                    rechazar[i] |= obl == "Sí"; df.at[i, campo] = np.nan
                elif not val[0] <= x <= val[1]:
                    grav = "rechazo" if obl == "Sí" else "advertencia"
                    e(i, campo, v, f"fuera de rango ({val[0]}–{val[1]} {unidad})" + ("" if grav == "rechazo" else ": se deja vacío"), grav)
                    rechazar[i] |= obl == "Sí"; df.at[i, campo] = np.nan
                else:
                    df.at[i, campo] = float(x)
            elif tipo == "cat":
                s = str(v).strip()
                s = {"SÍ": "SI", "Si": "SI", "si": "SI", "No": "NO", "no": "NO", "hombre": "Hombre", "mujer": "Mujer"}.get(s, s)
                if s not in val:
                    grav = "rechazo" if obl == "Sí" else "advertencia"
                    e(i, campo, v, f"valor no permitido (use: {' / '.join(val)})", grav)
                    rechazar[i] |= obl == "Sí"; df.at[i, campo] = POR_DEFECTO.get(campo, np.nan)
                else:
                    df.at[i, campo] = s
            elif tipo == "fecha":
                f = pd.to_datetime(v, dayfirst=True, errors="coerce")
                if pd.isna(f):
                    e(i, campo, v, "fecha no válida (use dd-mm-aaaa)", "rechazo"); rechazar[i] = True
                else:
                    df.at[i, campo] = f.strftime("%Y-%m-%d")
            elif campo == "id_paciente" and PARECE_RUT.match(str(v)):
                e(i, campo, "(oculto)", "parece un RUT: use un código anónimo", "rechazo"); rechazar[i] = True
    imc_calc = pd.to_numeric(df["peso"], errors="coerce") / (pd.to_numeric(df["talla"], errors="coerce") / 100) ** 2
    usar = pd.to_numeric(df["imc"], errors="coerce").isna() & imc_calc.between(12, 70)
    df.loc[usar, "imc"] = imc_calc[usar].round(1)
    dup = df.duplicated(subset=["id_paciente", "fecha_emp"], keep="first") & ~rechazar
    for i in df.index[dup]:
        e(i, "id_paciente + fecha_emp", f"{df.at[i, 'id_paciente']} {df.at[i, 'fecha_emp']}", "examen duplicado", "rechazo")
    rechazar |= dup
    df["rechazada"] = rechazar
    return df, err


def asegurar_bd(con):
    con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))
    if not con.execute("SELECT COUNT(*) FROM tipos_indicacion").fetchone()[0]:
        from servicio_cdss import guardar_matriz
        guardar_matriz(con)
    for js in sorted(CARPETA.glob("modelo_ecnt_*.json")):
        nombre = js.stem.replace("modelo_ecnt_", "")
        if con.execute("SELECT 1 FROM modelos WHERE nombre = ?", (nombre,)).fetchone():
            continue
        m = json.loads(js.read_text(encoding="utf-8"))
        con.execute("INSERT INTO modelos (nombre, archivo_json, fecha_entrenamiento, n_variables, auc_test, corte_moderado, "
                    "corte_alto, activo, parametros_json) VALUES (?,?,?,?,?,?,?,0,?)",
                    (nombre, js.name, m.get("fecha_entrenamiento"), len(m["numericas"]) + len(m["categoricas"]),
                     m.get("metricas_test", {}).get("auc"), m["cortes_semaforo"]["moderado_desde"],
                     m["cortes_semaforo"]["alto_desde"], json.dumps(m, ensure_ascii=False)))


def validacion_externa(y, p, motor, rng):
    from sklearn.metrics import brier_score_loss, roc_auc_score
    y, p = np.asarray(y), np.asarray(p)
    aucs = []
    for _ in range(1000):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() != y[i].max():
            aucs.append(roc_auc_score(y[i], p[i]))
    logit = np.log(p / (1 - p))
    from sklearn.linear_model import LogisticRegression
    pend = LogisticRegression(C=1e12, max_iter=1000).fit(logit.reshape(-1, 1), y).coef_[0][0]
    obs, pred = y.mean(), p.mean()
    ajuste = np.log(obs / (1 - obs)) - np.log(pred / (1 - pred))          # recalibración del intercepto
    resumen = pd.DataFrame({"Métrica": [
        "Pacientes con diagnóstico informado", "Con al menos una ECNT", "AUC", "IC 95 % del AUC",
        "AUC en Paine (referencia)", "Riesgo medio predicho", "Prevalencia observada", "Pendiente de calibración (ideal 1)",
        "Brier", "Ajuste sugerido del intercepto (recalibración)"],
        "Valor": [len(y), int(y.sum()), round(roc_auc_score(y, p), 3),
                  f"{np.percentile(aucs, 2.5):.3f} – {np.percentile(aucs, 97.5):.3f}",
                  round(motor.m["metricas_test"]["auc"], 3), f"{pred:.1%}", f"{obs:.1%}", round(pend, 2),
                  round(brier_score_loss(y, p), 3), round(ajuste, 3)]})
    cat = pd.Series([motor.categoria(x) for x in p])
    sem = pd.DataFrame({"pacientes": cat.value_counts(), "% con ECNT": pd.Series(y).groupby(cat).mean().round(3)}
                       ).reindex(["Leve", "Moderado", "Alto"])
    return resumen, sem, ajuste


def cargar(ruta):
    ruta = Path(ruta)
    ficha = leer_ficha(ruta)
    cod = ficha["codigo"]
    print(f"Establecimiento: {ficha['nombre']} ({ficha['comuna']}) — código {cod}")
    datos = pd.read_excel(ruta, sheet_name="Datos", dtype={"id_paciente": str})
    df, errores = validar(datos)
    ok = df[~df["rechazada"]].copy()
    print(f"a-b) Filas leídas: {len(df):,} | válidas: {len(ok):,} | rechazadas: {int(df['rechazada'].sum()):,} "
          f"| advertencias: {sum(e['gravedad'] == 'advertencia' for e in errores):,}")

    con = sqlite3.connect(BD)
    con.execute("PRAGMA foreign_keys = ON")
    asegurar_bd(con)
    if con.execute("SELECT 1 FROM establecimientos WHERE id_establecimiento = ?", (cod,)).fetchone():
        # recarga del mismo establecimiento: se borran sus datos anteriores para no duplicar
        con.execute("DELETE FROM pacientes WHERE id_paciente LIKE ?", (f"{cod}-%",))
        print(f"   (ya existían datos de {cod}: se reemplazan)")
    con.execute("INSERT OR REPLACE INTO establecimientos (id_establecimiento, nombre, comuna, region, tipo, ruralidad, "
                "categoria_modelo, es_cohorte_entrenamiento, responsable_datos) VALUES (?,?,?,?,?,?,NULL,0,?)",
                (cod, ficha["nombre"], ficha["comuna"], ficha.get("region"), ficha["tipo"], ficha.get("ruralidad"),
                 ficha.get("responsable_datos")))
    id_carga = con.execute("INSERT INTO cargas (archivo, filas_leidas, filas_rechazadas, id_establecimiento, detalle) "
                           "VALUES (?,?,?,?,?)", (ruta.name, len(df), int(df["rechazada"].sum()), cod,
                                                  f"fecha extracción: {ficha.get('fecha_extraccion')}")).lastrowid
    con.executemany("INSERT INTO errores_carga VALUES (?,?,?,?,?,?)",
                    [(id_carga, x["fila_excel"], x["campo"], x["valor"], x["problema"], x["gravedad"]) for x in errores])

    # ---- c) pacientes, exámenes, diagnósticos
    ok["id_bd"] = cod + "-" + ok["id_paciente"].astype(str).str.strip()
    nul = lambda v: None if pd.isna(v) else v                                   # noqa: E731
    pac = ok.drop_duplicates("id_bd")
    con.executemany("INSERT INTO pacientes (id_paciente, sexo, nacionalidad, id_carga) VALUES (?,?,?,?)",
                    [(r.id_bd, r.sexo, nul(r.nacionalidad), id_carga) for r in pac.itertuples()])
    cols = ["fecha_emp", "edad", "pas", "pad", "peso", "talla", "imc", "cintura", "glicemia", "colesterol", "audit", "fuma",
            "escolaridad", "ocupacion", "estado_civil", "prevision"]
    con.executemany(
        "INSERT INTO examenes_emp (id_paciente, fecha_emp, edad_emp, pas, pad, peso, talla, imc, cintura, glicemia, colesterol, "
        "audit, fuma, escolaridad, ocupacion, estado_civil, prevision, id_establecimiento, origen, id_carga) "
        f"VALUES (?{', ?' * len(cols)}, ?, 'carga_establecimiento', ?)",
        [(r["id_bd"], *[nul(r[c]) if c != "edad" else int(r[c]) for c in cols], cod, id_carga) for _, r in ok.iterrows()])
    dx = [(r["id_bd"], nombre, f"Carga {cod}") for _, r in ok.iterrows() for c, nombre in DX.items() if r[c] == "SI"]
    con.executemany("INSERT OR IGNORE INTO diagnosticos_ecnt (id_paciente, ecnt, fuente) VALUES (?,?,?)", dx)
    con.execute("UPDATE cargas SET pacientes_cargados=?, examenes_cargados=? WHERE id_carga=?", (len(pac), len(ok), id_carga))
    print(f"c) Cargados: {len(pac):,} pacientes, {len(ok):,} EMP, {len(dx):,} diagnósticos")

    # ---- d) riesgo con el modelo sin territorio
    id_modelo, archivo = con.execute("SELECT id_modelo, archivo_json FROM modelos WHERE nombre = ?",
                                     (MODELO_EXTERNO,)).fetchone()
    motor = Motor(CARPETA / archivo)
    emp = pd.read_sql("SELECT e.*, p.sexo, p.nacionalidad FROM examenes_emp e JOIN pacientes p USING (id_paciente) "
                      "WHERE e.id_carga = ?", con, params=(id_carga,)).rename(columns={"edad_emp": "edad"})
    res = []
    for r in emp.to_dict("records"):
        x = motor.calcular({k: nul(v) for k, v in r.items()})
        res.append((r["id_examen"], id_modelo, int(x["calculable"]), x["motivo"] or None, x["logit"], x["probabilidad"],
                    x["categoria"], json.dumps([{k: a[k] for k in ("variable", "valor", "aporte")} for a in x["aportes"]],
                                               ensure_ascii=False, default=str) if x["calculable"] else None))
    con.executemany("INSERT INTO evaluaciones_riesgo (id_examen, id_modelo, calculable, motivo_no_calculable, logit, "
                    "probabilidad, categoria, aportes_json) VALUES (?,?,?,?,?,?,?,?)", res)
    # indicaciones no farmacológicas (capa 3)
    from motor_reglas import aplicar, cargar_reglas
    from servicio_cdss import guardar_indicaciones
    reglas = cargar_reglas()
    id_eval = dict(con.execute("SELECT id_examen, id_evaluacion FROM evaluaciones_riesgo r JOIN examenes_emp e "
                               "USING (id_examen) WHERE e.id_carga = ?", (id_carga,)).fetchall())
    dx_fila = {(r["id_bd"], r["fecha_emp"]): {c: r[c] for c in DX} for _, r in ok.iterrows()}
    for r, x in zip(emp.to_dict("records"), res):
        p = {k: nul(v) for k, v in r.items()} | dx_fila.get((r["id_paciente"], r["fecha_emp"]), {})
        guardar_indicaciones(con, id_eval[r["id_examen"]], aplicar(p, reglas, x[6] if x[2] else None))
    con.commit()
    emp["prob"] = [r[5] for r in res]
    calc = emp["prob"].notna()
    print(f"d) Riesgo calculado con el modelo '{MODELO_EXTERNO}': {calc.sum():,} de {len(emp):,} EMP "
          f"(no calculables por falta de un dato: {(~calc).sum():,})")
    print(pd.Series([r[6] for r in res]).value_counts().to_string())

    # ---- e) validación externa (si hay diagnósticos informados)
    salida_val = CARPETA / f"validacion_externa_{cod}.xlsx"
    informado = ok[list(DX)].isin(SINO).any(axis=1)
    y = ok.loc[informado, list(DX)].eq("SI").any(axis=1).astype(int)
    prob_por_examen = emp.set_index(["id_paciente", "fecha_emp"])["prob"]
    claves = list(zip(ok.loc[informado, "id_bd"], ok.loc[informado, "fecha_emp"]))
    p_inf = prob_por_examen.reindex(claves).to_numpy(dtype=float)
    usable = ~pd.isna(p_inf)
    if usable.sum() >= 30 and y.values[usable].min() != y.values[usable].max():
        resumen, sem, ajuste = validacion_externa(y.values[usable], p_inf[usable].astype(float), motor,
                                                  np.random.default_rng(2026))
        print("\ne) VALIDACIÓN EXTERNA\n" + resumen.to_string(index=False) + "\n\nSemáforo:\n" + sem.to_string())
        with pd.ExcelWriter(salida_val) as w:
            resumen.to_excel(w, sheet_name="Resumen", index=False)
            sem.to_excel(w, sheet_name="Semaforo")
        print(f"   Guardado: {salida_val.name}")
    else:
        print("\ne) Sin diagnósticos suficientes (≥ 30 pacientes con ECNT informada y ambos grupos) para validar el modelo.")

    # ---- f) reporte de errores para devolver al establecimiento
    if errores:
        salida_err = CARPETA / f"errores_carga_{cod}.xlsx"
        pd.DataFrame(errores).sort_values(["gravedad", "fila_excel"], ascending=[False, True]).to_excel(salida_err, index=False)
        print(f"f) Reporte de errores y advertencias: {salida_err.name}")
    con.close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--plantilla":
        crear_plantilla(CARPETA / "plantilla_carga_EMP.xlsx")
    elif len(sys.argv) > 1:
        cargar(sys.argv[1])
    else:
        crear_plantilla(CARPETA / "plantilla_carga_EMP.xlsx")
        print("Para cargar una plantilla llena:  python cargar_establecimiento.py \"plantilla_llena.xlsx\"")
