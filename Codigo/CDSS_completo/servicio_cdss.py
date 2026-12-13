"""
servicio_cdss.py — Une las 3 capas del CDSS sobre la base de datos
==================================================================
    datos del paciente -> motor_ecnt (riesgo) -> motor_reglas (indicaciones) -> cdss_ecnt.db

Lo usan:
  · cargar_bd.py     para cargar la matriz y generar las indicaciones de la cohorte de Paine
  · app_cdss.py      para la interfaz web (evaluar y guardar pacientes nuevos)
"""

import csv
import json
import sqlite3
from datetime import date
from pathlib import Path

from motor_ecnt import RANGOS, Motor
from motor_reglas import aplicar, cargar_reglas, cargar_tipos

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
BD = DATOS / "cdss_ecnt.db"

DX_BD = {"HTA": "dx_hta", "DM": "dx_dm", "EPOC": "dx_epoc", "ERC": "dx_erc",
         "Cardiopatía isquémica": "dx_cardiopatia_isquemica", "Insuficiencia cardiaca": "dx_insuficiencia_cardiaca",
         "Enfermedad cerebrovascular": "dx_acv"}
NUMERICOS = ["edad", "pas", "pad", "peso", "talla", "imc", "cintura", "glicemia", "colesterol", "audit"]


def conectar():
    con = sqlite3.connect(BD)
    con.execute("PRAGMA foreign_keys = ON")
    return con


COLS_REGLAS = ["id_regla", "dominio", "variable", "operador", "umbral", "umbral_max", "valor_texto", "excepto_si",
               "solo_si", "recomendacion", "tipo", "prioridad", "pregunta_apertura", "opcion_1", "opcion_2", "opcion_3",
               "apoyo_familiar", "derivacion", "proximo_control", "fuente", "validada_por", "vigente"]
COLS_CONTEXTO = ["id_contexto", "variable", "operador", "valor_texto", "considere", "fuente", "reemplaza_a", "vigente"]


def _csv(nombre):
    with open(CARPETA / nombre, encoding="utf-8-sig") as fh:
        return [{k: (v.strip() if v and v.strip() != "" else None) for k, v in r.items()}
                for r in csv.DictReader(fh, delimiter=";")]


def migrar(con):
    """Bases creadas antes de la matriz v4: la tabla reglas_clinicas no tiene las columnas nuevas -> se rehace.
    No toca pacientes, EMP ni evaluaciones."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(reglas_clinicas)")}
    if cols and "solo_si" not in cols:                       # anterior a la matriz v5
        con.execute("DROP TABLE reglas_clinicas")
    con.executescript((CARPETA / "schema.sql").read_text(encoding="utf-8"))


def guardar_matriz(con):
    """Copia tipos_indicacion.csv, reglas_clinicas.csv y contexto_conversacion.csv a la base (reemplaza las anteriores).
    Los CSV son la fuente: la base guarda una copia para trazabilidad y para la pestaña Matriz de reglas."""
    migrar(con)
    tipos = cargar_tipos()
    con.executemany("INSERT OR REPLACE INTO tipos_indicacion VALUES (:tipo, :nombre, :que_incluye, :ejemplo, "
                    ":responsable_sugerido, :orden)", tipos)
    reglas, ctx = _csv("reglas_clinicas.csv"), _csv("contexto_conversacion.csv")
    con.execute("DELETE FROM reglas_clinicas")
    con.executemany(f"INSERT INTO reglas_clinicas ({', '.join(COLS_REGLAS)}) VALUES ({', '.join(':' + c for c in COLS_REGLAS)})",
                    [{c: r.get(c) for c in COLS_REGLAS} for r in reglas])
    con.execute("DELETE FROM contexto_conversacion")
    con.executemany(f"INSERT INTO contexto_conversacion ({', '.join(COLS_CONTEXTO)}) "
                    f"VALUES ({', '.join(':' + c for c in COLS_CONTEXTO)})", [{c: r.get(c) for c in COLS_CONTEXTO} for r in ctx])
    return len(tipos), len(reglas)


def sincronizar_matriz():
    """Al abrir la aplicación: deja la base al día con los CSV (por si se editó un texto)."""
    if not BD.exists():
        return
    con = conectar()
    try:
        guardar_matriz(con)
        con.commit()
    finally:
        con.close()


# =============================================================================
# Plan acordado con la persona
# =============================================================================
DISPOSICIONES = ("No lo ha pensado", "Lo está pensando", "Está listo para empezar", "Ya lo está haciendo")
DECISIONES = ("Acordada", "Adaptada", "No por ahora", "Derivación indicada")


def guardar_plan(datos):
    """Guarda un plan nuevo (nunca borra los anteriores). datos = {id_paciente, id_examen, profesional, disposicion,
    barreras: [..], meta, confianza, acompanante, proximo_control, indicaciones: [{id_regla, decision,
    opcion_elegida, texto_adaptado, texto_acordado}]}"""
    from datetime import datetime
    pid = (datos.get("id_paciente") or "").strip()
    ind = datos.get("indicaciones") or []
    if not pid:
        raise ValueError("Falta el ID del paciente.")
    if not ind:
        raise ValueError("No hay indicaciones para acordar.")
    disp = datos.get("disposicion") or None
    if disp and disp not in DISPOSICIONES:
        raise ValueError(f"Disposición no válida: {disp}")
    conf = datos.get("confianza")
    conf = None if conf in (None, "") else int(conf)
    if conf is not None and not 0 <= conf <= 10:
        raise ValueError("La confianza va de 0 a 10.")
    for i in ind:
        if i.get("decision") not in DECISIONES:
            raise ValueError(f"Falta decidir la indicación {i.get('id_regla')} (Acordada, Adaptada o No por ahora).")
        if i["decision"] == "Acordada" and i.get("opcion_elegida") not in (1, 2, 3, "1", "2", "3"):
            raise ValueError(f"En {i['id_regla']} marque cuál opción se acordó.")
        if i["decision"] == "Adaptada" and not (i.get("texto_adaptado") or "").strip():
            raise ValueError(f"En {i['id_regla']} escriba la indicación adaptada.")
    con = conectar()
    try:
        migrar(con)
        if not con.execute("SELECT 1 FROM pacientes WHERE id_paciente = ?", (pid,)).fetchone():
            raise ValueError(f"No existe el paciente {pid}.")
        cur = con.execute(
            "INSERT INTO plan_consensuado (id_paciente, id_examen, fecha_hora, profesional, disposicion, barreras, meta, "
            "confianza, acompanante, proximo_control) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (pid, datos.get("id_examen"), datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             (datos.get("profesional") or "").strip() or None, disp,
             "|".join(datos.get("barreras") or []) or None, (datos.get("meta") or "").strip() or None, conf,
             (datos.get("acompanante") or "").strip() or None, datos.get("proximo_control") or None))
        id_plan = cur.lastrowid
        con.executemany("INSERT INTO plan_indicacion VALUES (?,?,?,?,?,?)",
                        [(id_plan, i["id_regla"], i["decision"],
                          int(i["opcion_elegida"]) if i["decision"] == "Acordada" else None,
                          (i.get("texto_adaptado") or "").strip() or None if i["decision"] == "Adaptada" else None,
                          (i.get("texto_acordado") or "").strip() or None) for i in ind])
        con.commit()
        return {"ok": True, "id_plan": id_plan}
    finally:
        con.close()


def planes_paciente(id_paciente):
    """Planes guardados de un paciente, del más reciente al más antiguo."""
    con = conectar()
    con.row_factory = sqlite3.Row
    try:
        migrar(con)
        planes = [dict(r) for r in con.execute(
            "SELECT p.*, e.fecha_emp FROM plan_consensuado p LEFT JOIN examenes_emp e USING (id_examen) "
            "WHERE p.id_paciente = ? ORDER BY p.fecha_hora DESC, p.id_plan DESC", (id_paciente,))]
        for p in planes:
            p["barreras"] = p["barreras"].split("|") if p["barreras"] else []
            p["indicaciones"] = [dict(r) for r in con.execute(
                "SELECT * FROM plan_indicacion WHERE id_plan = ? ORDER BY rowid", (p["id_plan"],))]
        return planes
    finally:
        con.close()


def guardar_indicaciones(con, id_evaluacion, indicaciones):
    con.executemany("INSERT INTO recomendaciones VALUES (?,?,?,?,?,?)",
                    [(id_evaluacion, i, a["indicacion"], a["tipo"], ", ".join(a["reglas"]), "; ".join(a["motivos"]))
                     for i, a in enumerate(indicaciones, 1)])


def limpiar_entrada(datos):
    """Convierte lo que llega del formulario a tipos correctos. Vacío -> None. Calcula IMC si falta."""
    p = {}
    for k, v in datos.items():
        if isinstance(v, str):
            v = v.strip()
        p[k] = None if v in ("", None) else v
    for k in NUMERICOS:
        if p.get(k) is not None:
            p[k] = float(str(p[k]).replace(",", "."))
    if p.get("imc") is None and p.get("peso") and p.get("talla"):
        p["imc"] = round(p["peso"] / (p["talla"] / 100) ** 2, 1)
    return p


ESTABLECIMIENTOS_MODELO = ["CESFAM R. Moya", "CESFAM M. Á. Solar", "Posta Huelquén", "PSR Pintué", "Posta Chada",
                           "Posta Abrantes", "PSR Rangue / otra"]


def elegir_modelo(p):
    """Paine -> modelo núcleo + social (usa el territorio). Otro establecimiento -> modelo sin territorio."""
    nombre = "nucleo_social" if p.get("establecimiento") in ESTABLECIMIENTOS_MODELO else "sin_territorio"
    return Motor(CARPETA / f"modelo_ecnt_{nombre}.json"), nombre


def evaluar(datos, motor=None, reglas=None):
    """Calcula riesgo + indicaciones SIN guardar. Devuelve un diccionario listo para mostrar."""
    reglas = reglas or cargar_reglas()
    p = limpiar_entrada(datos)
    if p.get("establecimiento") not in ESTABLECIMIENTOS_MODELO:
        p["establecimiento"] = None
    motor = motor or elegir_modelo(p)[0]
    fuera = [f"{k} = {p[k]:g} fuera de rango ({RANGOS[k][0]}–{RANGOS[k][1]})"
             for k in RANGOS if p.get(k) is not None and not RANGOS[k][0] <= p[k] <= RANGOS[k][1]]
    r = motor.calcular(p)
    ind = aplicar(p, reglas, r["categoria"] if r["calculable"] else None)
    return {"paciente": p, "calculable": r["calculable"], "motivo": r["motivo"], "logit": r["logit"],
            "probabilidad": r["probabilidad"], "categoria": r["categoria"], "modelo": motor.ruta.name,
            "aportes": [{k: a[k] for k in ("variable", "valor", "aporte")} for a in r["aportes"]],
            "indicaciones": ind, "advertencias": fuera}


def ingresar_paciente(datos):
    """Guarda un paciente nuevo (o un EMP nuevo de un paciente existente), calcula y guarda riesgo e indicaciones."""
    con = conectar()
    try:
        res = evaluar(datos)
        id_modelo = con.execute("SELECT id_modelo FROM modelos WHERE archivo_json = ?", (res["modelo"],)).fetchone()[0]
        p = res["paciente"]
        if not p.get("id_paciente") or p.get("sexo") not in ("Hombre", "Mujer", "Intersexual", "No informado", "Desconocido") or p.get("edad") is None:
            raise ValueError("Faltan datos obligatorios: id_paciente, sexo y edad.")
        if res["advertencias"]:
            raise ValueError("Corrija los valores fuera de rango: " + "; ".join(res["advertencias"]))
        pid = p["id_paciente"]
        if not pid.upper().startswith("MANUAL-"):
            pid = "MANUAL-" + pid
        fecha = p.get("fecha_emp") or date.today().isoformat()
        con.execute("INSERT OR IGNORE INTO pacientes (id_paciente, sexo, nacionalidad) VALUES (?,?,?)",
                    (pid, p["sexo"], p.get("nacionalidad")))
        cols = ["pas", "pad", "peso", "talla", "imc", "cintura", "glicemia", "colesterol", "audit", "fuma",
                "salud_mental", "escolaridad", "ocupacion", "estado_civil", "prevision", "establecimiento"]
        cur = con.execute(
            f"INSERT INTO examenes_emp (id_paciente, fecha_emp, edad_emp, {', '.join(cols)}, origen) "
            f"VALUES (?, ?, ?{', ?' * len(cols)}, 'ingreso_manual')",
            (pid, fecha, int(p["edad"]), *[p.get(c) for c in cols]))
        id_examen = cur.lastrowid
        for nombre, clave in DX_BD.items():
            if p.get(clave) == "SI":
                con.execute("INSERT OR IGNORE INTO diagnosticos_ecnt (id_paciente, ecnt, fuente) VALUES (?,?,?)",
                            (pid, nombre, "Ingreso manual"))
        cur = con.execute("INSERT INTO evaluaciones_riesgo (id_examen, id_modelo, calculable, motivo_no_calculable, "
                          "logit, probabilidad, categoria, aportes_json) VALUES (?,?,?,?,?,?,?,?)",
                          (id_examen, id_modelo, int(res["calculable"]), res["motivo"] or None, res["logit"],
                           res["probabilidad"], res["categoria"],
                           json.dumps(res["aportes"], ensure_ascii=False, default=str) if res["calculable"] else None))
        guardar_indicaciones(con, cur.lastrowid, res["indicaciones"])
        con.commit()
        res.update({"guardado": True, "id_paciente": pid, "id_examen": id_examen, "fecha_emp": fecha})
        return res
    except sqlite3.IntegrityError as e:
        con.rollback()
        raise ValueError(f"No se pudo guardar ({e}). ¿Ya existe un EMP de ese paciente en esa fecha?")
    finally:
        con.close()


def historial(limite=15):
    con = conectar()
    try:
        filas = con.execute(
            "SELECT e.id_paciente, e.fecha_emp, e.edad_emp, p.sexo, ROUND(100*r.probabilidad,1), r.categoria, "
            "(SELECT COUNT(*) FROM recomendaciones c WHERE c.id_evaluacion = r.id_evaluacion) "
            "FROM examenes_emp e JOIN pacientes p USING (id_paciente) JOIN v_evaluacion_vigente r USING (id_examen) "
            "WHERE e.origen = 'ingreso_manual' ORDER BY e.id_examen DESC LIMIT ?", (limite,)).fetchall()
        return [dict(zip(["id_paciente", "fecha_emp", "edad", "sexo", "riesgo_pct", "categoria", "n_indicaciones"], f))
                for f in filas]
    finally:
        con.close()
