"""
cargar_bd.py — Crea la base de datos SQLite del CDSS y carga los datos del EMP
==============================================================================
Bloque 1 del plan técnico: diccionario de datos + esquema + base cargada.

Qué hace, paso a paso:
  1. Crea la base "cdss_ecnt.db" con las tablas de schema.sql (si ya existe, la vuelve a crear).
  2. Lee el Excel del EMP y lo limpia con la MISMA función que usa el motor (preparar_desde_emp).
  3. Carga pacientes, exámenes (EMP) y diagnósticos de ECNT.
  4. Registra los modelos (archivos .json) y deja activo el modelo núcleo + social.
  5. Calcula el riesgo de cada EMP con el motor y lo guarda (evaluaciones_riesgo).
  6. Carga la Matriz de Reglas Clínicas desde reglas_clinicas.csv.
  7. Verifica la integridad de la carga (filas del Excel = filas cargadas + rechazadas).
  8. Exporta el diccionario de datos a Excel.

Uso (o botón ▶ de VS Code):
    python cargar_bd.py
    python cargar_bd.py "ruta/prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx"

Salida (en la carpeta del script):
    cdss_ecnt.db             la base de datos (NO subir a GitHub: tiene datos clínicos)
    diccionario_datos.xlsx   qué es cada variable, tipo, unidad, rango y de dónde viene
"""

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from motor_ecnt import RANGOS, Motor, preparar_desde_emp

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
BD = DATOS / "cdss_ecnt.db"
MODELO_ACTIVO = "nucleo_social"

# Establecimientos de la cohorte de entrenamiento (Paine). código propio -> (nombre, tipo, ruralidad, categoría del modelo)
ESTABLECIMIENTOS_PAINE = {
    "PAINE-MOYA": ("CESFAM Dr. Raúl Moya", "CESFAM", "Urbano", "CESFAM R. Moya"),
    "PAINE-SOLAR": ("CESFAM Dr. Miguel Ángel Solar", "CESFAM", "Urbano", "CESFAM M. Á. Solar"),
    "PAINE-HUELQUEN": ("Posta Huelquén", "Posta / PSR", "Rural", "Posta Huelquén"),
    "PAINE-PINTUE": ("PSR Pintué", "Posta / PSR", "Rural", "PSR Pintué"),
    "PAINE-CHADA": ("Posta Chada", "Posta / PSR", "Rural", "Posta Chada"),
    "PAINE-ABRANTES": ("Posta Abrantes", "Posta / PSR", "Rural", "Posta Abrantes"),
    "PAINE-RANGUE": ("PSR Rangue", "Posta / PSR", "Rural", "PSR Rangue / otra"),
}

ECNT = {"HTA": "HTA", "DM": "DM", "EPOC": "EPOC", "Enfermedad renal crónica": "ERC",
        "IAM/cardiopatia isquémica": "Cardiopatía isquémica", "Insuficiencia cardiaca": "Insuficiencia cardiaca",
        "Enfermedad cerebrovascular": "Enfermedad cerebrovascular"}

# -----------------------------------------------------------------------------
# Diccionario de datos: UNA fuente de verdad para documentar cada campo
# (tabla, campo, tipo, unidad, rango o valores, columna de origen en el EMP, ¿lo usa el modelo?, descripción)
# -----------------------------------------------------------------------------
DICCIONARIO = [
    ("pacientes", "id_paciente", "TEXT", "", "PAINE-000001 …", "ID", "No", "ID anónimo. No se guarda RUT ni nombre."),
    ("pacientes", "sexo", "TEXT", "", "Hombre / Mujer / Intersexual / No informado / Desconocido", "SEXO", "Sí",
     "Referencia del modelo: Hombre. Intersexual, No informado y Desconocido: punto medio entre hombre y mujer (con rango)."),
    ("pacientes", "nacionalidad", "TEXT", "", "Chilena / Extranjera", "NACIONALIDAD", "Sí", "Referencia: Chilena."),
    ("pacientes", "pueblo_originario", "TEXT", "", "SI / NO", "PUEBLO ORIGINARIO", "No", "Pertenencia declarada."),
    ("examenes_emp", "fecha_emp", "DATE", "", "AAAA-MM-DD", "FECHA ATENCION", "No", "Fecha del EMP (Excel guarda número de serie)."),
    ("examenes_emp", "edad_emp", "INTEGER", "años", "15–64", "EDAD AL EMP", "Sí", "Edad al momento del examen (no la edad actual)."),
    ("examenes_emp", "pas", "REAL", "mmHg", "60–260", "21,- PRESIÓN ARTERIAL SISTÓLICA", "Sí", "Fuera de rango -> NULL."),
    ("examenes_emp", "pad", "REAL", "mmHg", "30–160", "23,- PRESIÓN ARTERIAL DIASTÓLICA", "Sí", "Fuera de rango -> NULL."),
    ("examenes_emp", "peso", "REAL", "kg", "30–250", "12,- PESO (KG)", "No", "Fuera de rango -> NULL."),
    ("examenes_emp", "talla", "REAL", "cm", "120–220", "13,- TALLA (CM)", "No", "Si viene en metros (1,2–2,2) se pasa a cm."),
    ("examenes_emp", "imc", "REAL", "kg/m²", "12–70", "imc", "Sí", "Índice de masa corporal = peso / talla²."),
    ("examenes_emp", "cintura", "REAL", "cm", "45–200", "18,- CIRCUNFERENCIA CINTURA (CM)", "Sí", "Fuera de rango -> NULL."),
    ("examenes_emp", "glicemia", "REAL", "mg/dL", "40–600", "25,- RESULTADO GLICEMIA (MG/DL)", "Sí", "Glicemia en ayunas."),
    ("examenes_emp", "colesterol", "REAL", "mg/dL", "60–500", "34,- COLESTEROL TOTAL (MG/DL)", "Solo extendido", "Colesterol total."),
    ("examenes_emp", "audit", "REAL", "puntos", "0–40", "7,- PUNTAJE TOTAL (AUDIT)", "Solo extendido",
     "Si declara no beber y no tiene AUDIT -> 0 (imputación lógica)."),
    ("examenes_emp", "fuma", "TEXT", "", "SI / NO", "8.- EMPA ¿USTED FUMA?", "Solo extendido", ""),
    ("examenes_emp", "salud_mental", "TEXT", "", "SI / NO / Sin dato", "Preguntas 9, 10 y 11", "Solo extendido",
     "SI si responde SI a alguna de las 3 preguntas."),
    ("examenes_emp", "tos", "TEXT", "", "SI / NO / Sin dato", "29.- ¿HA TENIDO TOS PRODUCTIVA…?", "Solo extendido", ""),
    ("examenes_emp", "escolaridad", "TEXT", "", "Básica incompleta o menos / Básica completa / Media incompleta / Media o más / Sin dato",
     "ESCOLARIDAD", "Sí", "Referencia: Media o más."),
    ("examenes_emp", "ocupacion", "TEXT", "", "Remunerado dependiente / Remunerado independiente / Dueña de casa / Sin ocupación / cesante / Estudiante / Otra",
     "OCUPACION", "Sí", "Referencia: Remunerado dependiente."),
    ("examenes_emp", "estado_civil", "TEXT", "", "Soltero(a) / Casado(a) / conviviente / Separado/divorciado/viudo / Desconocido",
     "ESTADO CIVIL", "Sí", "Referencia: Soltero(a)."),
    ("examenes_emp", "prevision", "TEXT", "", "Fonasa A / Fonasa B / Fonasa C / Fonasa D / Isapre / otra", "CONVENIO", "Sí",
     "Referencia: Fonasa D / Isapre / otra."),
    ("examenes_emp", "establecimiento", "TEXT", "", "CESFAM R. Moya / CESFAM M. Á. Solar / Posta Huelquén / PSR Pintué / Posta Chada / Posta Abrantes / PSR Rangue / otra",
     "ESTABLECIMIENTO", "Sí", "Referencia: CESFAM R. Moya. Indicador del territorio."),
    ("examenes_emp", "sector", "TEXT", "", "Sector 1 … Sector 6", "SECTOR", "No", "Sector de inscripción."),
    ("examenes_emp", "origen", "TEXT", "", "carga_excel / ingreso_manual", "—", "No", "Cómo llegó el dato al sistema."),
    ("diagnosticos_ecnt", "ecnt", "TEXT", "", "HTA, DM, EPOC, ERC, Cardiopatía isquémica, Insuficiencia cardiaca, Enfermedad cerebrovascular",
     "Columnas HTA, DM, EPOC, …", "Desenlace", "Una fila por cada ECNT registrada. Tener ≥1 = desenlace del modelo."),
    ("evaluaciones_riesgo", "probabilidad", "REAL", "0–1", "0–1", "Calculado por motor_ecnt.py", "Resultado",
     "Probabilidad de tener una ECNT."),
    ("evaluaciones_riesgo", "categoria", "TEXT", "", "Leve / Moderado / Alto / No calculable", "Calculado", "Resultado",
     "Semáforo según los cortes del modelo activo."),
    ("evaluaciones_riesgo", "aportes_json", "TEXT", "", "JSON", "Calculado", "Resultado",
     "Aporte β·z de cada variable: explica por qué el riesgo es alto o bajo."),
]


def buscar_excel():
    for nivel in [CARPETA, *list(CARPETA.parents)[:3]]:
        for p in sorted(nivel.rglob("*riesgo TESIS*.xlsx")):
            if not p.name.startswith("~$") and "_con_riesgo" not in p.name:
                return p
    sys.exit("[ERROR] No encontré el Excel 'prueba de bd riesgo TESIS...'.")


def limpio(v):
    """NaN de pandas -> None de SQL."""
    if v is None:
        return None
    if isinstance(v, float) and np.isnan(v):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    return v


def main(ruta_excel):
    print(f"Base de origen: {ruta_excel}")
    if BD.exists():
        BD.unlink()                                    # se recrea desde cero: la carga es reproducible
    con = sqlite3.connect(BD)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))
    con.executemany("INSERT INTO establecimientos (id_establecimiento, nombre, comuna, region, tipo, ruralidad, "
                    "categoria_modelo, es_cohorte_entrenamiento) VALUES (?, ?, 'Paine', 'Metropolitana', ?, ?, ?, 1)",
                    [(k, *v) for k, v in ESTABLECIMIENTOS_PAINE.items()])
    print(f"1. Base creada: {BD.name} (con {len(ESTABLECIMIENTOS_PAINE)} establecimientos de Paine)")

    # ---- 2. leer y limpiar
    f = pd.read_excel(ruta_excel)
    d = preparar_desde_emp(f)
    d["fecha_emp"] = pd.to_datetime(pd.to_numeric(f["FECHA ATENCION"], errors="coerce"), unit="D",
                                    origin="1899-12-30").dt.strftime("%Y-%m-%d")
    peso = pd.to_numeric(f["12,- PESO (KG)"], errors="coerce")
    talla = pd.to_numeric(f["13,- TALLA (CM)"], errors="coerce")
    talla = talla.where(~talla.between(1.2, 2.2), talla * 100)          # metros -> cm
    d["peso"] = peso.where(peso.between(30, 250))
    d["talla"] = talla.where(talla.between(120, 220))
    d["sector"] = f["SECTOR"].where(f["SECTOR"] != "NO INFORMADO")
    po = f["PUEBLO ORIGINARIO"].fillna("Ninguno")
    d["pueblo_originario"] = np.where(po.isin(["Ninguno", "No Sabe", "No Contesta"]), "NO", "SI")
    d["id_paciente"] = [f"PAINE-{int(i):06d}" for i in f["ID"]]
    d["edad"] = d["edad"].round().astype("Int64")
    d["id_establecimiento"] = d["establecimiento"].map({v[3]: k for k, v in ESTABLECIMIENTOS_PAINE.items()})

    # Valores anulados en la limpieza (centinelas, aberrantes): crudo con dato, limpio sin dato
    anulados = 0
    from motor_ecnt import COLUMNAS_EMP
    for var, col in COLUMNAS_EMP.items():
        crudo = pd.to_numeric(f[col], errors="coerce")
        anulados += int((crudo.notna() & d[var].isna()).sum())
    validos = d["edad"].notna()
    rechazados = d[~validos]
    d = d[validos]
    print(f"2. Filas leídas: {len(f):,} | válidas: {len(d):,} | rechazadas (sin edad): "
          f"{len(rechazados):,} | valores anulados por centinela/rango: {anulados:,}")

    cur = con.execute("INSERT INTO cargas (archivo, filas_leidas) VALUES (?, ?)", (Path(ruta_excel).name, len(f)))
    id_carga = cur.lastrowid

    # ---- 3. pacientes, exámenes, diagnósticos
    con.executemany("INSERT INTO pacientes VALUES (?, ?, ?, ?, ?)",
                    [(r.id_paciente, r.sexo, r.nacionalidad, r.pueblo_originario, id_carga) for r in d.itertuples()])
    cols = ["id_paciente", "fecha_emp", "edad", "pas", "pad", "peso", "talla", "imc", "cintura", "glicemia",
            "colesterol", "audit", "fuma", "salud_mental", "tos", "escolaridad", "ocupacion", "estado_civil",
            "prevision", "establecimiento", "sector", "id_establecimiento"]
    con.executemany(
        "INSERT INTO examenes_emp (id_paciente, fecha_emp, edad_emp, pas, pad, peso, talla, imc, cintura, glicemia, "
        "colesterol, audit, fuma, salud_mental, tos, escolaridad, ocupacion, estado_civil, prevision, "
        f"establecimiento, sector, id_establecimiento, origen, id_carga) VALUES ({', '.join('?' * len(cols))}, 'carga_excel', ?)",
        [tuple(limpio(v) for v in fila) + (id_carga,) for fila in d[cols].itertuples(index=False)])
    dx = []
    for col, nombre in ECNT.items():
        tiene = pd.to_numeric(f.loc[d.index, col], errors="coerce").fillna(0) > 0
        dx += [(pid, nombre, "Base EMP Paine (sin fecha)") for pid in d.loc[tiene, "id_paciente"]]
    con.executemany("INSERT INTO diagnosticos_ecnt (id_paciente, ecnt, fuente) VALUES (?, ?, ?)", dx)
    print(f"3. Pacientes: {len(d):,} | EMP: {len(d):,} | diagnósticos ECNT: {len(dx):,}")

    # ---- 4. modelos
    for js in sorted(CARPETA.glob("modelo_ecnt_*.json")):
        m = json.loads(js.read_text(encoding="utf-8"))
        nombre = js.stem.replace("modelo_ecnt_", "")
        con.execute("INSERT INTO modelos (nombre, archivo_json, fecha_entrenamiento, n_variables, auc_test, "
                    "corte_moderado, corte_alto, activo, parametros_json) VALUES (?,?,?,?,?,?,?,?,?)",
                    (nombre, js.name, m.get("fecha_entrenamiento"), len(m["numericas"]) + len(m["categoricas"]),
                     m.get("metricas_test", {}).get("auc"), m["cortes_semaforo"]["moderado_desde"],
                     m["cortes_semaforo"]["alto_desde"], int(nombre == MODELO_ACTIVO), json.dumps(m, ensure_ascii=False)))
    id_modelo, archivo = con.execute("SELECT id_modelo, archivo_json FROM modelos WHERE activo = 1").fetchone()
    print(f"4. Modelos registrados: {con.execute('SELECT COUNT(*) FROM modelos').fetchone()[0]} "
          f"| activo: {MODELO_ACTIVO}")

    # ---- 5. evaluaciones con el modelo activo (se leen los EMP DESDE la base, como lo hará el dashboard)
    motor = Motor(CARPETA / archivo)
    emp = pd.read_sql("SELECT e.*, p.sexo, p.nacionalidad FROM examenes_emp e JOIN pacientes p USING (id_paciente)", con)
    emp = emp.rename(columns={"edad_emp": "edad"})
    filas = []
    for r in emp.to_dict("records"):
        res = motor.calcular({k: limpio(v) for k, v in r.items()})
        filas.append((r["id_examen"], id_modelo, int(res["calculable"]), res["motivo"] or None, res["logit"],
                      res["probabilidad"], res["categoria"],
                      json.dumps([{k: a[k] for k in ("variable", "valor", "aporte")} for a in res["aportes"]],
                                 ensure_ascii=False, default=str) if res["calculable"] else None))
    con.executemany("INSERT INTO evaluaciones_riesgo (id_examen, id_modelo, calculable, motivo_no_calculable, logit, "
                    "probabilidad, categoria, aportes_json) VALUES (?,?,?,?,?,?,?,?)", filas)
    print(f"5. Evaluaciones de riesgo guardadas: {len(filas):,}")

    # ---- 6. Matriz de reglas clínicas + indicaciones de cada evaluación
    from motor_reglas import aplicar, cargar_reglas
    from servicio_cdss import DX_BD, guardar_indicaciones, guardar_matriz
    n_tipos, n_reglas = guardar_matriz(con)
    reglas = cargar_reglas()
    dx = pd.read_sql("SELECT id_paciente, ecnt FROM diagnosticos_ecnt", con)
    dx_por_pac = dx.groupby("id_paciente")["ecnt"].apply(set).to_dict()
    id_eval = dict(con.execute("SELECT id_examen, id_evaluacion FROM evaluaciones_riesgo").fetchall())
    n_ind = 0
    for r, f_eval in zip(emp.to_dict("records"), filas):
        p = {k: limpio(v) for k, v in r.items()}
        for nombre, clave in DX_BD.items():
            p[clave] = "SI" if nombre in dx_por_pac.get(r["id_paciente"], ()) else "NO"
        ind = aplicar(p, reglas, f_eval[6] if f_eval[2] else None)
        guardar_indicaciones(con, id_eval[r["id_examen"]], ind)
        n_ind += len(ind)
    print(f"6. Matriz cargada: {n_tipos} tipos de indicación y {n_reglas} reglas (por validar) | "
          f"indicaciones generadas: {n_ind:,} ({n_ind / len(filas):.1f} por paciente)")

    # ---- 7. integridad
    n_pac = con.execute("SELECT COUNT(*) FROM pacientes").fetchone()[0]
    n_emp = con.execute("SELECT COUNT(*) FROM examenes_emp").fetchone()[0]
    con.execute("UPDATE cargas SET pacientes_cargados=?, examenes_cargados=?, filas_rechazadas=?, valores_anulados=?, "
                "detalle=? WHERE id_carga=?", (n_pac, n_emp, len(rechazados), anulados,
                                                f"modelo activo: {MODELO_ACTIVO}", id_carga))
    con.commit()
    ok = n_emp + len(rechazados) == len(f)
    errores_fk = con.execute("PRAGMA foreign_key_check").fetchall()
    print(f"7. Integridad: {n_emp:,} cargadas + {len(rechazados):,} rechazadas = {n_emp + len(rechazados):,} "
          f"de {len(f):,} filas -> {'OK (100 %)' if ok else 'REVISAR'} | errores de llaves foráneas: {len(errores_fk)}")

    # ---- 8. diccionario de datos
    pd.DataFrame(DICCIONARIO, columns=["Tabla", "Campo", "Tipo", "Unidad", "Rango / valores permitidos",
                                       "Columna de origen (EMP)", "¿Lo usa el modelo?", "Descripción"]).to_excel(
        CARPETA / "diccionario_datos.xlsx", index=False)
    print("8. Diccionario de datos exportado: diccionario_datos.xlsx")

    # ---- Consultas de ejemplo
    print("\nEJEMPLO 1 — Semáforo actual:")
    print(pd.read_sql("SELECT categoria, COUNT(*) AS pacientes, ROUND(AVG(riesgo_pct), 1) AS riesgo_medio_pct "
                      "FROM v_riesgo_actual GROUP BY categoria ORDER BY riesgo_medio_pct", con).to_string(index=False))
    print("\nEJEMPLO 2 — Un paciente (lo que mostrará el dashboard):")
    print(pd.read_sql("SELECT id_paciente, sexo, edad_emp, pas, pad, imc, glicemia, establecimiento, riesgo_pct, categoria "
                      "FROM v_riesgo_actual WHERE id_paciente = 'PAINE-003622'", con).T.to_string(header=False))
    con.close()
    print(f"\nListo. Abre {BD.name} con 'DB Browser for SQLite' o la extensión 'SQLite Viewer' de VS Code.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(buscar_excel()))
