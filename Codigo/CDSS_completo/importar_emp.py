"""
importar_emp.py — Carga un Excel del EMP a la base del CDSS, calcula riesgo e indicaciones, y exporta resultados
================================================================================================================
Acepta DOS formatos de Excel (los detecta solo):
  A) Base histórica del EMP (columnas ID_PACIENTE, FECHA DE NACIMIENTO, EDAD PACIENTE, FECHA ATENCION, …,
     estratifdicaion): VARIOS EMP por paciente -> permite la curva de evolución.
  B) Base del estudio ("prueba de bd riesgo TESIS…": columnas ID, EDAD AL EMP, imc, Desenlace, …): 1 EMP por paciente.

Pasos de una importación:
  1. Detectar el formato y llevarlo a las columnas que entiende el motor (edad AL EMP, IMC, fecha).
  2. Limpiar con la MISMA función que usó el entrenamiento (motor_ecnt.preparar_desde_emp).
  3. Diagnósticos conocidos: de "estratifdicaion" (código CIE-10 + fecha). Un diagnóstico cuenta para un EMP
     solo si su fecha es anterior o igual a ese EMP (así la alerta "confirmar HTA" no aparece a quien ya la tenía).
  4. Guardar pacientes y EMP (un EMP repetido -misma persona, misma fecha- se omite).
  5. Calcular riesgo (modelo núcleo + social si es de Paine; sin territorio si no) e indicaciones.
  6. Dejar todo listo para exportar a Excel y para buscar por ID.

Uso desde la terminal (la interfaz web hace lo mismo con un botón):
    python importar_emp.py "BBDD_ANONIMIZADA_por_ID.xlsx"              (agrega a la base)
    python importar_emp.py "BBDD_ANONIMIZADA_por_ID.xlsx" --reemplazar (vacía los pacientes y carga de nuevo)
"""

import io
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from motor_ecnt import Motor, preparar_desde_emp
from motor_reglas import aplicar, cargar_contexto, cargar_reglas, conversacion

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
BD = DATOS / "cdss_ecnt.db"

ESTABLECIMIENTOS_PAINE = {  # código -> (nombre, tipo, ruralidad, categoría que conoce el modelo)
    "PAINE-MOYA": ("CESFAM Dr. Raúl Moya", "CESFAM", "Urbano", "CESFAM R. Moya"),
    "PAINE-SOLAR": ("CESFAM Dr. Miguel Ángel Solar", "CESFAM", "Urbano", "CESFAM M. Á. Solar"),
    "PAINE-HUELQUEN": ("Posta Huelquén", "Posta / PSR", "Rural", "Posta Huelquén"),
    "PAINE-PINTUE": ("PSR Pintué", "Posta / PSR", "Rural", "PSR Pintué"),
    "PAINE-CHADA": ("Posta Chada", "Posta / PSR", "Rural", "Posta Chada"),
    "PAINE-ABRANTES": ("Posta Abrantes", "Posta / PSR", "Rural", "Posta Abrantes"),
    "PAINE-RANGUE": ("PSR Rangue", "Posta / PSR", "Rural", "PSR Rangue / otra"),
}
COD_POR_CATEGORIA = {v[3]: k for k, v in ESTABLECIMIENTOS_PAINE.items()}

# CIE-10 -> ECNT del desenlace (primeras 3 letras/dígitos del código)
CIE10 = {**{c: "HTA" for c in ["I10", "I11", "I12", "I13", "I15"]},
         **{c: "DM" for c in ["E10", "E11", "E12", "E13", "E14"]},
         "J44": "EPOC", "N18": "ERC", "I50": "Insuficiencia cardiaca",
         **{c: "Cardiopatía isquémica" for c in ["I20", "I21", "I22", "I23", "I24", "I25"]},
         **{f"I{n}": "Enfermedad cerebrovascular" for n in range(60, 70)}}
DX_CLAVE = {"HTA": "dx_hta", "DM": "dx_dm", "EPOC": "dx_epoc", "ERC": "dx_erc",
            "Cardiopatía isquémica": "dx_cardiopatia_isquemica", "Insuficiencia cardiaca": "dx_insuficiencia_cardiaca",
            "Enfermedad cerebrovascular": "dx_acv"}
COL_DX_TESIS = {"HTA": "HTA", "DM": "DM", "EPOC": "EPOC", "Enfermedad renal crónica": "ERC",
                "IAM/cardiopatia isquémica": "Cardiopatía isquémica", "Insuficiencia cardiaca": "Insuficiencia cardiaca",
                "Enfermedad cerebrovascular": "Enfermedad cerebrovascular"}


def nul(v):
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return float(v)
    return v


def fecha(serie):
    """Fecha en cualquier formato (fecha de Excel, número de serie de Excel o texto dd/mm/aaaa)."""
    if pd.api.types.is_datetime64_any_dtype(serie):
        return serie
    num = pd.to_numeric(serie, errors="coerce")
    desde_serie = pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce").where(num.between(20000, 60000))
    texto = pd.to_datetime(serie.where(num.isna()).astype("string"), dayfirst=True, errors="coerce")
    return desde_serie.fillna(texto)


# =============================================================================
# 1. Detectar formato y adaptar
# =============================================================================
def adaptar(f):
    """Devuelve (f adaptado con las columnas que pide preparar_desde_emp, formato, info)."""
    f = f.copy()
    f.columns = [str(c).strip() for c in f.columns]
    info = {}
    if "ID_PACIENTE" in f.columns:                                   # ---- formato A: base histórica
        formato = "historica"
        f["ID"] = f["ID_PACIENTE"].astype(str).str.strip()
        f["_fecha"] = fecha(f["FECHA ATENCION"])
        # Edad AL EMP: con la fecha de nacimiento; si no está, con la edad actual menos el tiempo transcurrido
        nac = pd.to_datetime(f["FECHA DE NACIMIENTO"].astype("string"), format="%d/%m/%Y", errors="coerce")
        edad_nac = (f["_fecha"] - nac).dt.days / 365.25
        partes = f["EDAD PACIENTE"].astype("string").str.extract(r"(\d+)\s*años\s*(\d+)\s*meses\s*(\d+)")
        edad_actual = partes[0].astype(float) + partes[1].astype(float) / 12 + partes[2].astype(float) / 365.25
        ref = (nac + pd.to_timedelta(edad_actual * 365.25, unit="D")).dropna()
        extraccion = ref.median() if len(ref) else pd.Timestamp.today()
        edad_alt = edad_actual - (extraccion - f["_fecha"]).dt.days / 365.25
        f["EDAD AL EMP"] = np.floor(edad_nac.fillna(edad_alt))
        info["edad_estimada"] = int(edad_nac.isna().sum() - edad_alt[edad_nac.isna()].isna().sum())
        # IMC: el registrado si es plausible; si no, peso / talla²
        peso = pd.to_numeric(f["12,- PESO (KG)"], errors="coerce")
        talla = pd.to_numeric(f["13,- TALLA (CM)"], errors="coerce")
        talla = talla.where(~talla.between(1.2, 2.2), talla * 100)
        imc = pd.to_numeric(f["15,- I,M,C,"], errors="coerce").where(lambda s: s.between(12, 70))
        f["imc"] = imc.fillna((peso / (talla / 100) ** 2).where(lambda s: s.between(12, 70)))
        f["ESTADO CIVIL"] = f["ESTADO CIVIL"].replace({"Separado(a) de Hecho": "Separado(a)"})
        f["_estrat"] = f.get("estratifdicaion")
    elif {"ID", "EDAD AL EMP"} <= set(f.columns):                     # ---- formato B: base del estudio
        formato = "estudio"
        f["ID"] = "PAINE-" + pd.to_numeric(f["ID"], errors="coerce").fillna(0).astype(int).astype(str).str.zfill(6)
        f["_fecha"] = fecha(f["FECHA ATENCION"])
        f["_estrat"] = None
    else:
        raise ValueError("No reconozco el formato del Excel: debe tener la columna ID_PACIENTE (base del EMP) "
                         "o ID + EDAD AL EMP (base del estudio).")
    for col in ["PRAIS", "Desenlace"]:
        f[col] = f[col] if col in f.columns else np.nan
    return f, formato, info


def diagnosticos(f, formato):
    """Lista por fila de (ecnt, fecha del registro o None)."""
    filas = []
    if formato == "historica":
        for txt in f["_estrat"]:
            dx = {}
            for fd, cod in re.findall(r"(\d{8})\s*\[([A-Z]\d{2})", str(txt) if pd.notna(txt) else ""):
                if cod in CIE10:
                    d = pd.to_datetime(fd, format="%Y%m%d", errors="coerce")
                    e = CIE10[cod]
                    dx[e] = min(dx[e], d) if e in dx and pd.notna(d) else d
            filas.append(dx)
    else:
        for _, r in f.iterrows():
            filas.append({e: None for c, e in COL_DX_TESIS.items()
                          if c in f.columns and pd.to_numeric(r[c], errors="coerce") > 0})
    return filas


# =============================================================================
# 2-5. Importar
# =============================================================================
def asegurar_bd(con):
    from servicio_cdss import migrar
    migrar(con)
    con.executemany("INSERT OR IGNORE INTO establecimientos (id_establecimiento, nombre, comuna, region, tipo, ruralidad, "
                    "categoria_modelo, es_cohorte_entrenamiento) VALUES (?, ?, 'Paine', 'Metropolitana', ?, ?, ?, 1)",
                    [(k, *v) for k, v in ESTABLECIMIENTOS_PAINE.items()])
    for js in sorted(CARPETA.glob("modelo_ecnt_*.json")):
        nombre = js.stem.replace("modelo_ecnt_", "")
        if not con.execute("SELECT 1 FROM modelos WHERE nombre = ?", (nombre,)).fetchone():
            m = json.loads(js.read_text(encoding="utf-8"))
            con.execute("INSERT INTO modelos (nombre, archivo_json, fecha_entrenamiento, n_variables, auc_test, "
                        "corte_moderado, corte_alto, activo, parametros_json) VALUES (?,?,?,?,?,?,?,?,?)",
                        (nombre, js.name, m.get("fecha_entrenamiento"), len(m["numericas"]) + len(m["categoricas"]),
                         m.get("metricas_test", {}).get("auc"), m["cortes_semaforo"]["moderado_desde"],
                         m["cortes_semaforo"]["alto_desde"], int(nombre == "nucleo_social"), json.dumps(m)))
    from servicio_cdss import guardar_matriz
    guardar_matriz(con)                  # copia la matriz vigente (CSV) a la base; migra bases anteriores a la v4


def importar(origen, nombre_archivo="archivo.xlsx", reemplazar=False, avisar=print):
    """origen = ruta o bytes del Excel. Devuelve un resumen (dict)."""
    f = pd.read_excel(io.BytesIO(origen) if isinstance(origen, (bytes, bytearray)) else origen)
    f, formato, info = adaptar(f)
    d = preparar_desde_emp(f)
    d["id_paciente"] = f["ID"].values
    d["fecha_emp"] = f["_fecha"].dt.strftime("%Y-%m-%d").values
    d["edad"] = pd.to_numeric(f["EDAD AL EMP"], errors="coerce").values
    peso = pd.to_numeric(f.get("12,- PESO (KG)"), errors="coerce")
    talla = pd.to_numeric(f.get("13,- TALLA (CM)"), errors="coerce")
    d["peso"] = peso.where(peso.between(30, 250)).values
    d["talla"] = talla.where(~talla.between(1.2, 2.2), talla * 100).where(lambda s: s.between(120, 220)).values
    d["sector"] = f["SECTOR"].values if "SECTOR" in f.columns else None
    po = f["PUEBLO ORIGINARIO"].fillna("Ninguno") if "PUEBLO ORIGINARIO" in f.columns else pd.Series("Ninguno", index=f.index)
    d["pueblo_originario"] = np.where(po.isin(["Ninguno", "No Sabe", "No Contesta"]), "NO", "SI")
    d["id_establecimiento"] = d["establecimiento"].map(COD_POR_CATEGORIA)
    d["_dx"] = diagnosticos(f, formato)

    errores = []
    ok = pd.Series(True, index=d.index)
    for i, r in d.iterrows():
        prob = [p for p, malo in [("sin ID", not r["id_paciente"] or r["id_paciente"] in ("nan", "PAINE-000000")),
                                  ("sin fecha de atención", pd.isna(r["fecha_emp"])),
                                  ("sin edad", pd.isna(r["edad"]) or not 0 <= r["edad"] <= 120)] if malo]
        if prob:
            ok[i] = False
            errores.append({"fila_excel": int(i) + 2, "id": str(r["id_paciente"]), "problema": "; ".join(prob)})
    d = d[ok]
    avisar(f"Formato: {formato} | filas: {len(f):,} | válidas: {len(d):,} | rechazadas: {len(errores):,}")

    if reemplazar and BD.exists():
        BD.unlink()                      # base nueva desde cero (con el esquema y la matriz vigentes)
    con = sqlite3.connect(BD)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        asegurar_bd(con)
        id_carga = con.execute("INSERT INTO cargas (archivo, filas_leidas, filas_rechazadas, detalle) VALUES (?,?,?,?)",
                               (nombre_archivo, len(f), len(errores), f"formato {formato}")).lastrowid
        # pacientes (datos estables: los del último EMP)
        ult = d.sort_values("fecha_emp").drop_duplicates("id_paciente", keep="last")
        con.executemany("INSERT OR IGNORE INTO pacientes (id_paciente, sexo, nacionalidad, pueblo_originario, id_carga) "
                        "VALUES (?,?,?,?,?)", [(r.id_paciente, r.sexo, r.nacionalidad, r.pueblo_originario, id_carga)
                                               for r in ult.itertuples()])
        # diagnósticos (primera fecha conocida)
        dx_pac = {}
        for pid, dx in zip(d["id_paciente"], d["_dx"]):
            for e, fe in dx.items():
                actual = dx_pac.setdefault(pid, {})
                if e not in actual or (pd.notna(fe) and (pd.isna(actual[e]) or fe < actual[e])):
                    actual[e] = fe
        con.executemany("INSERT OR IGNORE INTO diagnosticos_ecnt (id_paciente, ecnt, fecha_registro, fuente) VALUES (?,?,?,?)",
                        [(pid, e, fe.strftime("%Y-%m-%d") if pd.notna(fe) else None, nombre_archivo)
                         for pid, dx in dx_pac.items() for e, fe in dx.items()])
        # EMP
        cols = ["pas", "pad", "peso", "talla", "imc", "cintura", "glicemia", "colesterol", "audit", "fuma", "salud_mental",
                "tos", "escolaridad", "ocupacion", "estado_civil", "prevision", "establecimiento", "sector", "id_establecimiento"]
        nuevos, repetidos = [], 0
        for r in d.to_dict("records"):
            cur = con.execute(
                f"INSERT OR IGNORE INTO examenes_emp (id_paciente, fecha_emp, edad_emp, {', '.join(cols)}, origen, id_carga) "
                f"VALUES (?, ?, ?{', ?' * len(cols)}, 'carga_excel', ?)",
                (r["id_paciente"], r["fecha_emp"], int(r["edad"]), *[nul(r[c]) for c in cols], id_carga))
            if cur.rowcount:
                nuevos.append((cur.lastrowid, r))
            else:
                repetidos += 1
        avisar(f"EMP nuevos: {len(nuevos):,} | ya existían (se omiten): {repetidos:,}. Calculando riesgo e indicaciones…")

        # riesgo + indicaciones
        modelos = {n: (con.execute("SELECT id_modelo FROM modelos WHERE nombre = ?", (n,)).fetchone()[0],
                       Motor(CARPETA / f"modelo_ecnt_{n}.json")) for n in ("nucleo_social", "sin_territorio")}
        reglas = cargar_reglas()
        cats = {}
        for id_examen, r in nuevos:
            p = {k: nul(v) for k, v in r.items() if not k.startswith("_")}
            fe = pd.Timestamp(r["fecha_emp"])
            for e, clave in DX_CLAVE.items():                 # diagnóstico conocido a la fecha de ESE EMP
                fdx = r["_dx"].get(e, False)
                p[clave] = "SI" if fdx is not False and (fdx is None or pd.isna(fdx) or fdx <= fe) else "NO"
            nombre = "nucleo_social" if p.get("establecimiento") in COD_POR_CATEGORIA else "sin_territorio"
            id_modelo, motor = modelos[nombre]
            x = motor.calcular(p)
            rango = x.get("rango") or (None, None)
            cur = con.execute("INSERT INTO evaluaciones_riesgo (id_examen, id_modelo, calculable, motivo_no_calculable, logit, "
                              "probabilidad, categoria, aportes_json, prob_min, prob_max, nota) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (id_examen, id_modelo, int(x["calculable"]), x["motivo"] or None, x["logit"],
                               x["probabilidad"], x["categoria"],
                               json.dumps([{k: a[k] for k in ("variable", "valor", "aporte")} for a in x["aportes"]],
                                          ensure_ascii=False, default=str) if x["calculable"] else None,
                               rango[0], rango[1], x.get("nota") or None))
            ind = aplicar(p, reglas, x["categoria"] if x["calculable"] else None)
            con.executemany("INSERT INTO recomendaciones VALUES (?,?,?,?,?,?)",
                            [(cur.lastrowid, k, a["indicacion"], a["tipo"], ", ".join(a["reglas"]), "; ".join(a["motivos"]))
                             for k, a in enumerate(ind, 1)])
            cats[x["categoria"]] = cats.get(x["categoria"], 0) + 1
        con.execute("UPDATE cargas SET pacientes_cargados=?, examenes_cargados=? WHERE id_carga=?",
                    (int(d["id_paciente"].nunique()), len(nuevos), id_carga))
        con.commit()
    finally:
        con.close()
    varios = int((d.groupby("id_paciente").size() > 1).sum())
    resumen = {"id_carga": id_carga, "formato": formato, "filas": len(f), "validas": len(d), "rechazadas": len(errores),
               "pacientes": int(d["id_paciente"].nunique()), "emp_nuevos": len(nuevos), "emp_repetidos": repetidos,
               "pacientes_con_varios_emp": varios, "categorias": cats,
               "sexo": {k: int(v) for k, v in d.drop_duplicates("id_paciente")["sexo"].value_counts().items()}, "errores": errores[:200],
               "ejemplo_ids": d.loc[d["id_paciente"].isin(d["id_paciente"][d.duplicated("id_paciente")]), "id_paciente"]
               .drop_duplicates().head(5).tolist()}
    avisar(f"Listo. {resumen['categorias']} | pacientes con más de un EMP: {varios:,}")
    return resumen


# =============================================================================
# 6. Consultas para la interfaz
# =============================================================================
def _con():
    con = sqlite3.connect(BD)
    con.row_factory = sqlite3.Row
    return con


def ficha_paciente(id_paciente):
    """Todo lo de un paciente: datos, EMP en orden (curva), última evaluación con aportes e indicaciones."""
    con = _con()
    try:
        pac = con.execute("SELECT * FROM pacientes WHERE id_paciente = ? COLLATE NOCASE", (id_paciente.strip(),)).fetchone()
        if not pac:
            return None
        pid = pac["id_paciente"]
        emps = [dict(r) for r in con.execute(
            "SELECT e.*, r.id_evaluacion, r.probabilidad, ROUND(100*r.probabilidad,1) AS riesgo_pct, r.categoria, "
            "ROUND(100*r.prob_min,1) AS riesgo_min, ROUND(100*r.prob_max,1) AS riesgo_max, r.nota, "
            "r.motivo_no_calculable, r.aportes_json, m.nombre AS modelo, s.nombre AS nombre_establecimiento "
            "FROM examenes_emp e JOIN v_evaluacion_vigente r USING (id_examen) JOIN modelos m USING (id_modelo) "
            "LEFT JOIN establecimientos s USING (id_establecimiento) WHERE e.id_paciente = ? ORDER BY e.fecha_emp", (pid,))]
        for e in emps:
            e["indicaciones"] = [dict(r) for r in con.execute(
                "SELECT orden, indicacion, tipo, reglas, motivo FROM recomendaciones WHERE id_evaluacion = ? ORDER BY orden",
                (e["id_evaluacion"],))]
            e["aportes"] = json.loads(e.pop("aportes_json") or "[]")
        dx = [dict(r) for r in con.execute("SELECT ecnt, fecha_registro FROM diagnosticos_ecnt WHERE id_paciente = ?", (pid,))]
        tipos = {r["tipo"]: r["nombre"] for r in con.execute("SELECT tipo, nombre FROM tipos_indicacion")}
    finally:
        con.close()
    # Conversación del ÚLTIMO EMP, calculada en el momento desde los CSV vigentes (editar el CSV cambia la ficha)
    conv = None
    if emps:
        u = emps[-1]
        p = {k: u.get(k) for k in ("pas", "pad", "imc", "cintura", "glicemia", "colesterol", "audit", "fuma",
                                   "salud_mental", "escolaridad", "ocupacion", "estado_civil", "prevision", "establecimiento")}
        p.update(edad=u["edad_emp"], sexo=pac["sexo"], nacionalidad=pac["nacionalidad"])
        for d in dx:                       # diagnóstico conocido a la fecha de ese EMP (mismo criterio que la carga)
            clave = DX_CLAVE.get(d["ecnt"])
            if clave and (not d["fecha_registro"] or d["fecha_registro"] <= u["fecha_emp"]):
                p[clave] = "SI"
        cat = u["categoria"] if u["categoria"] in ("Leve", "Moderado", "Alto") else None
        conv = conversacion(p, cargar_reglas(), cargar_contexto(), cat)
        conv["id_examen"] = u["id_examen"]
        conv["fecha_emp"] = u["fecha_emp"]
    from servicio_cdss import planes_paciente
    return {"paciente": dict(pac), "emps": emps, "diagnosticos": dx, "tipos": tipos, "conversacion": conv,
            "planes": planes_paciente(pid)}


def sugerir(texto, limite=15):
    """IDs que empiezan con lo escrito (autocompletado). Si no hay, los que lo contienen."""
    t = texto.strip()
    con = sqlite3.connect(BD)
    try:
        ids = [r[0] for r in con.execute("SELECT id_paciente FROM pacientes WHERE id_paciente LIKE ? COLLATE NOCASE "
                                         "ORDER BY id_paciente LIMIT ?", (t + "%", limite))]
        if not ids:
            ids = [r[0] for r in con.execute("SELECT id_paciente FROM pacientes WHERE id_paciente LIKE ? COLLATE NOCASE "
                                             "ORDER BY id_paciente LIMIT ?", ("%" + t + "%", limite))]
        return ids
    finally:
        con.close()


def buscar(texto="", desde=None, hasta=None, categoria=None, solo_varios=False, limite=200):
    """Lista de pacientes (último EMP de cada uno) con filtros."""
    sql = ("SELECT v.id_paciente, v.sexo, v.fecha_emp, v.edad_emp, v.establecimiento, v.riesgo_pct, v.categoria, "
           "(SELECT COUNT(*) FROM examenes_emp e WHERE e.id_paciente = v.id_paciente) AS n_emp FROM v_riesgo_actual v WHERE 1=1")
    par = []
    if texto:
        sql += " AND v.id_paciente LIKE ?"; par.append(f"%{texto.strip()}%")
    if desde:
        sql += " AND v.fecha_emp >= ?"; par.append(desde)
    if hasta:
        sql += " AND v.fecha_emp <= ?"; par.append(hasta)
    if categoria:
        sql += " AND v.categoria = ?"; par.append(categoria)
    if solo_varios:
        sql += " AND (SELECT COUNT(*) FROM examenes_emp e WHERE e.id_paciente = v.id_paciente) > 1"
    sql += " ORDER BY v.fecha_emp DESC LIMIT ?"; par.append(int(limite))
    con = _con()
    try:
        return [dict(r) for r in con.execute(sql, par)]
    finally:
        con.close()


def exportar_excel(id_carga=None):
    """Excel de salida: una fila por EMP con riesgo, semáforo e indicaciones (el 'archivo de salida' del prof. Galindo)."""
    con = sqlite3.connect(BD)
    try:
        filtro, par = ("WHERE e.id_carga = ?", (id_carga,)) if id_carga else ("", ())
        df = pd.read_sql(
            "SELECT e.id_paciente AS ID_PACIENTE, e.fecha_emp AS FECHA_EMP, e.edad_emp AS EDAD, p.sexo AS SEXO, "
            "COALESCE(s.nombre, e.establecimiento) AS ESTABLECIMIENTO, e.pas AS PAS, e.pad AS PAD, e.imc AS IMC, "
            "e.cintura AS CINTURA, e.glicemia AS GLICEMIA, e.colesterol AS COLESTEROL, "
            "ROUND(100*r.probabilidad,1) AS RIESGO_PCT, r.categoria AS SEMAFORO, m.nombre AS MODELO, "
            "r.motivo_no_calculable AS MOTIVO_NO_CALCULABLE, "
            "(SELECT GROUP_CONCAT(c.indicacion, ' | ') FROM (SELECT indicacion FROM recomendaciones c "
            " WHERE c.id_evaluacion = r.id_evaluacion ORDER BY c.orden) c) AS INDICACIONES "
            "FROM examenes_emp e JOIN pacientes p USING (id_paciente) JOIN v_evaluacion_vigente r USING (id_examen) "
            f"JOIN modelos m USING (id_modelo) LEFT JOIN establecimientos s USING (id_establecimiento) {filtro} "
            "ORDER BY e.id_paciente, e.fecha_emp", con, params=par)
    finally:
        con.close()
    df["N_EMP_PACIENTE"] = df.groupby("ID_PACIENTE")["FECHA_EMP"].transform("count")
    # Cuántos puntos porcentuales subió (+) o bajó (−) el riesgo respecto del EMP anterior del mismo paciente
    df["CAMBIO_RIESGO_PUNTOS_VS_EMP_ANTERIOR"] = df.groupby("ID_PACIENTE")["RIESGO_PCT"].diff().round(1)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, sheet_name="Resultados", index=False)
        hoja = w.sheets["Resultados"]
        for col, ancho in zip("ABCDEFGHIJKLMNOPQR", [14, 12, 7, 8, 28, 7, 7, 7, 9, 10, 12, 11, 11, 15, 30, 90, 10, 14]):
            hoja.column_dimensions[col].width = ancho
        hoja.freeze_panes = "B2"
    return buf.getvalue(), len(df)


# =============================================================================
# 6b. Dashboard estadístico (población)
# =============================================================================
GRUPOS_EDAD = [("15–29", 15, 29), ("30–44", 30, 44), ("45–54", 45, 54), ("55–64", 55, 64)]
# Factores alterados (mismos cortes que la matriz de indicaciones v4 / Guía EMP MINSAL 2013).
# Cada factor: (nombre, variable que debe estar medida, condición)
FACTORES = [
    ("Presión > 130/80", ["pas", "pad"], lambda d: (d["pas"] > 130) | (d["pad"] > 80)),
    ("Sobrepeso (IMC 25–29,9)", ["imc"], lambda d: d["imc"].between(25, 29.999)),
    ("Obesidad (IMC ≥ 30)", ["imc"], lambda d: d["imc"] >= 30),
    ("Cintura de riesgo", ["cintura"], lambda d: d["cintura"] >= np.where(d["sexo"] == "Hombre", 94, 80)),
    ("Glicemia 100–125", ["glicemia"], lambda d: d["glicemia"].between(100, 125.999)),
    ("Glicemia ≥ 126", ["glicemia"], lambda d: d["glicemia"] >= 126),
    ("Colesterol ≥ 200", ["colesterol"], lambda d: d["colesterol"] >= 200),
    ("Fuma", ["fuma"], lambda d: d["fuma"] == "SI"),
    ("Alcohol de riesgo (AUDIT)", ["audit"], lambda d: d["audit"] >= np.where(d["edad_emp"] <= 19, 6,
                                                                              np.where(d["sexo"] == "Hombre", 8, 7))),
]


def grupo_edad(e):
    for nombre, a, b in GRUPOS_EDAD:
        if e is not None and a <= e <= b:
            return nombre
    return None


def dashboard(desde=None, hasta=None, categoria=None, sexo=None, establecimiento=None):
    """Por cada paciente, su último EMP dentro del rango de fechas. Filtros: período, nivel de riesgo y sexo.
    Devuelve indicadores, torta por establecimiento y barras por tramo de edad × factor alterado."""
    con = sqlite3.connect(BD)
    try:
        df = pd.read_sql(
            "WITH ult AS (SELECT id_paciente, MAX(fecha_emp) AS f FROM examenes_emp "
            "WHERE (? IS NULL OR fecha_emp >= ?) AND (? IS NULL OR fecha_emp <= ?) GROUP BY id_paciente) "
            "SELECT e.id_paciente, e.fecha_emp, e.edad_emp, p.sexo, COALESCE(s.nombre, e.establecimiento, 'Sin dato') AS establecimiento, "
            "e.pas, e.pad, e.imc, e.cintura, e.glicemia, e.colesterol, e.fuma, e.audit, "
            "ROUND(100*r.probabilidad,1) AS riesgo_pct, r.categoria "
            "FROM ult JOIN examenes_emp e ON e.id_paciente = ult.id_paciente AND e.fecha_emp = ult.f "
            "JOIN pacientes p ON p.id_paciente = e.id_paciente JOIN v_evaluacion_vigente r ON r.id_examen = e.id_examen "
            "LEFT JOIN establecimientos s ON s.id_establecimiento = e.id_establecimiento",
            con, params=(desde or None, desde or None, hasta or None, hasta or None))
        rango = con.execute("SELECT MIN(fecha_emp), MAX(fecha_emp) FROM examenes_emp").fetchone()
    finally:
        con.close()
    total_periodo = len(df)
    lista_establecimientos = sorted(df["establecimiento"].dropna().unique().tolist())
    if establecimiento:
        df = df[df["establecimiento"] == establecimiento]
    if sexo == "Otros":
        df = df[~df["sexo"].isin(["Hombre", "Mujer"])]
    elif sexo:
        df = df[df["sexo"] == sexo]
    niveles = [{"categoria": c, "pacientes": int((df["categoria"] == c).sum())}
               for c in ["Alto", "Moderado", "Leve", "No calculable"]]
    f = df[df["categoria"] == categoria] if categoria else df
    calc = f["riesgo_pct"].dropna()
    kpis = {"pacientes": int(len(f)), "pacientes_total_rango": total_periodo,
            "riesgo_promedio": round(float(calc.mean()), 1) if len(calc) else None,
            "edad_promedio": round(float(f["edad_emp"].mean()), 1) if len(f) else None,
            "pct_mujeres": round(100 * float((f["sexo"] == "Mujer").mean()), 1) if len(f) else None,
            "niveles": niveles}
    torta = (f.groupby("establecimiento").size().sort_values(ascending=False)
             .rename("pacientes").reset_index().to_dict("records"))
    # barras: tramo de edad (eje X) × factor alterado (leyenda)
    f = f.assign(grupo=f["edad_emp"].map(grupo_edad))
    for c in ("pas", "pad", "imc", "cintura", "glicemia", "colesterol", "audit"):
        f[c] = pd.to_numeric(f[c], errors="coerce")
    tramos = []
    for nombre, _, _ in GRUPOS_EDAD:
        g = f[f["grupo"] == nombre]
        fila = {"grupo": nombre, "personas": int(len(g)), "factores": []}
        for fac, vars_, cond in FACTORES:
            medidos = g[g[vars_].notna().any(axis=1)] if len(g) else g
            con_factor = int(cond(medidos).fillna(False).sum()) if len(medidos) else 0
            fila["factores"].append({"factor": fac, "personas": con_factor, "medidos": int(len(medidos)),
                                     "pct": round(100 * con_factor / len(medidos), 1) if len(medidos) else None})
        tramos.append(fila)
    return {"kpis": kpis, "torta": torta, "tramos": tramos, "factores": [x[0] for x in FACTORES],
            "fuera_de_tramo": int(f["grupo"].isna().sum()), "establecimientos": lista_establecimientos, "rango_fechas": {"min": rango[0], "max": rango[1]}}


# =============================================================================
# 7. Pacientes visualizados en el día
# =============================================================================
MESES_AUDITORIA = 3                      # la auditoría guarda los últimos 3 meses (ej. al 1-dic se ve desde el 1-sep)


def _purgar_auditoria(con):
    """Borra los registros de visualización con más de MESES_AUDITORIA meses."""
    con.execute(f"DELETE FROM visualizaciones WHERE fecha_hora < date('now', 'localtime', '-{MESES_AUDITORIA} months')")


def dias_visualizados():
    """Días de los últimos 3 meses en que se abrió al menos una ficha (para marcar el calendario)."""
    con = sqlite3.connect(BD)
    try:
        con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))
        _purgar_auditoria(con)
        con.commit()
        desde, hasta = con.execute(f"SELECT date('now', 'localtime', '-{MESES_AUDITORIA} months'), "
                                   "date('now', 'localtime')").fetchone()
        dias = [{"fecha": f, "pacientes": n} for f, n in con.execute(
            "SELECT substr(fecha_hora, 1, 10) AS f, COUNT(DISTINCT id_paciente) FROM visualizaciones GROUP BY f ORDER BY f")]
        return {"desde": desde, "hasta": hasta, "dias": dias}
    finally:
        con.close()


def registrar_visualizacion(id_paciente, accion="ficha"):
    from datetime import datetime
    con = sqlite3.connect(BD)
    try:
        con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))   # crea la tabla si la base es antigua
        pid = con.execute("SELECT id_paciente FROM pacientes WHERE id_paciente = ? COLLATE NOCASE", (id_paciente.strip(),)).fetchone()
        if pid:
            con.execute("INSERT INTO visualizaciones (id_paciente, fecha_hora, accion) VALUES (?,?,?)",
                        (pid[0], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), accion))
        _purgar_auditoria(con)
        con.commit()
    finally:
        con.close()


def visualizados(dia):
    """Un registro por paciente visto ese día (AAAA-MM-DD), con su último EMP, riesgo e indicaciones."""
    con = _con()
    try:
        con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))
        filas = con.execute(
            "SELECT z.id_paciente, MIN(z.fecha_hora) AS primera, MAX(z.fecha_hora) AS ultima, "
            "SUM(z.accion = 'ficha') AS veces, MAX(z.accion = 'reporte') AS reporte_impreso, "
            "v.sexo, v.edad_emp, v.fecha_emp, v.establecimiento, v.riesgo_pct, v.categoria, v.id_examen, "
            "(SELECT COUNT(*) FROM examenes_emp e WHERE e.id_paciente = z.id_paciente) AS n_emp "
            "FROM visualizaciones z JOIN v_riesgo_actual v USING (id_paciente) "
            "WHERE substr(z.fecha_hora, 1, 10) = ? GROUP BY z.id_paciente ORDER BY primera", (dia,)).fetchall()
        res = []
        for f in filas:
            d = dict(f)
            d["hora"] = d["primera"][11:16]
            d["indicaciones"] = " | ".join(r[0] for r in con.execute(
                "SELECT c.indicacion FROM recomendaciones c JOIN v_evaluacion_vigente r USING (id_evaluacion) "
                "WHERE r.id_examen = ? ORDER BY c.orden", (d["id_examen"],)))
            res.append(d)
        return res
    finally:
        con.close()


def exportar_visualizados(dia):
    l = visualizados(dia)
    df = pd.DataFrame([{"HORA_PRIMERA_VISTA": x["primera"][11:16], "HORA_ULTIMA_VISTA": x["ultima"][11:16],
                        "VECES_ABIERTA": x["veces"], "ID_PACIENTE": x["id_paciente"], "SEXO": x["sexo"],
                        "EDAD_ULTIMO_EMP": x["edad_emp"], "ESTABLECIMIENTO": x["establecimiento"],
                        "FECHA_ULTIMO_EMP": x["fecha_emp"], "N_EMP": x["n_emp"], "RIESGO_PCT": x["riesgo_pct"],
                        "SEMAFORO": x["categoria"], "REPORTE_IMPRESO": "SI" if x["reporte_impreso"] else "NO",
                        "INDICACIONES": x["indicaciones"]} for x in l])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame({"Listado de pacientes visualizados": [f"Día: {dia}", f"Pacientes: {len(df)}",
                                                            "Generado por el CDSS de riesgo de ECNT (prueba de concepto)"]}
                     ).to_excel(w, sheet_name="Resumen", index=False)
        df.to_excel(w, sheet_name="Pacientes", index=False)
        hoja = w.sheets["Pacientes"]
        for col, ancho in zip("ABCDEFGHIJKLM", [11, 11, 8, 14, 8, 9, 28, 12, 7, 10, 12, 10, 100]):
            hoja.column_dimensions[col].width = ancho
        hoja.freeze_panes = "E2"
        w.sheets["Resumen"].column_dimensions["A"].width = 60
    return buf.getvalue()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('Uso: python importar_emp.py "BBDD_ANONIMIZADA_por_ID.xlsx" [--reemplazar]')
    r = importar(sys.argv[1], Path(sys.argv[1]).name, reemplazar="--reemplazar" in sys.argv)
    contenido, n = exportar_excel(r["id_carga"])
    destino = CARPETA / f"resultados_{Path(sys.argv[1]).stem}.xlsx"
    destino.write_bytes(contenido)
    print(f"Excel de salida ({n:,} EMP): {destino}")
    if r["ejemplo_ids"]:
        print("IDs con varios EMP para probar la curva:", ", ".join(r["ejemplo_ids"]))
