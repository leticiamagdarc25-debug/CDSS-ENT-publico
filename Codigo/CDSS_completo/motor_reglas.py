"""
motor_reglas.py — Capa 3 del CDSS: indicaciones NO farmacológicas para CONVERSAR y ACORDAR con la persona
=========================================================================================================
Matriz v5 (18-11-2026): actualizada con la Circular B23 N°11 MINSAL 2023 (PSCV/HEARTS), el Marco operativo ECICEP
MINSAL 2021 y las Guías Alimentarias para Chile 2023; lo que esos documentos no cubren sigue la Guía EMP 2013.
Sin validación clínica formal.

Dos archivos editables (cambiar un texto del CSV cambia la ficha sin tocar el código):
  · reglas_clinicas.csv       23 reglas. Cada una:  variable  operador  valor  -> tarjeta de indicación con
                              pregunta de apertura, mensaje clave (recomendacion), 3 opciones (de la más simple a la
                              más exigente), apoyo de la familia, derivación y próximo control.
                              operadores: >  >=  <  <=  =  entre (umbral–umbral_max)  en (lista separada por |)
                              excepto_si: no se aplica si se cumple otra condición (ej. la alerta de HTA si ya tiene HTA)
                              solo_si:    se aplica SOLO si se cumple otra condición (ej. PAS 130–139 solo si tiene DM)
  · contexto_conversacion.csv 9 reglas "Considere al conversar" (X-01 a X-09): no son indicaciones, ajustan
                              la forma de conversar según escolaridad, ocupación, previsión, territorio, etc.

Variables derivadas (se calculan antes de evaluar, para no repetir lógica en las reglas):
    nivel_pa         Severa (≥ 180/110) / Elevada (≥ 140/90) / Sobre lo recomendado (> 130/80) / Normal
    n_ecnt           número de ECNT registradas (de las 7 del estudio)
    cintura_riesgo   SI si cintura ≥ 94 cm (hombre) o ≥ 80 cm (mujer, intersexual, no informado, desconocido)
    nivel_imc        Bajo peso / Normal / Sobrepeso / Obesidad
    nivel_audit      Bajo riesgo / Riesgo / Perjudicial o dependencia
                     (corte de riesgo: 8 en hombres; 7 en mujeres y sexo no binario; 6 entre 15 y 19 años; ≥ 16 perjudicial)
    dx_cv            SI si tiene cardiopatía isquémica, insuficiencia cardiaca o ACV
    categoria        Leve / Moderado / Alto (del motor de riesgo)
    factores_y_alto  SI si la categoría es Alto y se activan 3 o más reglas biomédicas o de patología

BREVEDAD: las alertas (tipo derivación) se muestran siempre; el resto hasta completar MAX_INDICACIONES,
primero las de prioridad 1 (condiciones conocidas y riesgo alto), luego una por tipo y luego por prioridad.
Las indicaciones con el mismo mensaje (ej. C-01 y C-02) se juntan en una sola tarjeta.
"""

import csv
from pathlib import Path

from rutas import CARPETA, DATOS  # noqa: E402  (carpeta del programa y carpeta de datos)
MAX_INDICACIONES = 6
CAMPOS_TARJETA = ("pregunta_apertura", "opcion_1", "opcion_2", "opcion_3", "apoyo_familiar", "derivacion",
                  "proximo_control", "fuente")
SEXOS_BINARIOS = ("Hombre", "Mujer")
DX_ECNT = ("dx_hta", "dx_dm", "dx_epoc", "dx_erc", "dx_cardiopatia_isquemica", "dx_insuficiencia_cardiaca", "dx_acv")


def _leer_csv(ruta):
    with open(ruta, encoding="utf-8-sig") as fh:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh, delimiter=";")
                if str(r.get("vigente", "1")).strip() != "0"]


def cargar_reglas(ruta=None):
    reglas = _leer_csv(Path(ruta) if ruta else CARPETA / "reglas_clinicas.csv")
    for r in reglas:
        for k in ("umbral", "umbral_max"):
            r[k] = float(r[k].replace(",", ".")) if r.get(k) else None
        r["prioridad"] = int(r.get("prioridad") or 2)
        for k in CAMPOS_TARJETA:
            r.setdefault(k, "")
    return reglas


def cargar_contexto(ruta=None):
    return _leer_csv(Path(ruta) if ruta else CARPETA / "contexto_conversacion.csv")


def cargar_tipos(ruta=None):
    ruta = Path(ruta) if ruta else CARPETA / "tipos_indicacion.csv"
    with open(ruta, encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def _num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def nivel_audit(audit, sexo, edad):
    """Guía EMP MINSAL 2013, p. 69: corte 8 en hombres, 7 en mujeres, 6 entre 15 y 19 años; ≥ 16 perjudicial."""
    a = _num(audit)
    if a is None:
        return None
    if a >= 16:
        return "Perjudicial o dependencia"
    e = _num(edad)
    corte = 6 if e is not None and 15 <= e <= 19 else 8 if sexo == "Hombre" else 7
    return "Riesgo" if a >= corte else "Bajo riesgo"


def derivadas(p):
    """Agrega variables derivadas al diccionario del paciente."""
    p = dict(p)
    cin, sexo, imc = _num(p.get("cintura")), p.get("sexo"), _num(p.get("imc"))
    if cin is not None:
        # Guía EMP: Hombre ≥ 94 cm, Mujer ≥ 80 cm. Intersexual / No informado / Desconocido: ≥ 80 cm (más sensible:
        # en prevención es preferible no dejar fuera a una persona en riesgo).
        p["cintura_riesgo"] = "SI" if cin >= (94 if sexo == "Hombre" else 80) else "NO"
    if imc is not None:
        p["nivel_imc"] = "Bajo peso" if imc < 18.5 else "Normal" if imc < 25 else "Sobrepeso" if imc < 30 else "Obesidad"
    pas, pad = _num(p.get("pas")), _num(p.get("pad"))
    if pas is not None or pad is not None:
        s, d = pas if pas is not None else 0, pad if pad is not None else 0
        # Circular B23 N°11 (2023): ≥ 180/110 diagnóstico inmediato; 140/90 confirmar con perfil; > 130/80 sobre lo recomendado
        p["nivel_pa"] = ("Severa" if s >= 180 or d >= 110 else "Elevada" if s >= 140 or d >= 90
                         else "Sobre lo recomendado" if s > 130 or d > 80 else "Normal")
    na = nivel_audit(p.get("audit"), sexo, p.get("edad"))
    if na:
        p["nivel_audit"] = na
    p["dx_cv"] = "SI" if any(p.get(k) == "SI" for k in ("dx_cardiopatia_isquemica", "dx_insuficiencia_cardiaca",
                                                         "dx_acv")) else "NO"
    p["n_ecnt"] = sum(p.get(k) == "SI" for k in DX_ECNT)     # ECNT registradas a la fecha del EMP (multimorbilidad)
    return p


def _cumple(valor, operador, umbral, umbral_max, texto):
    if valor is None or valor == "":
        return False
    if operador == "=":
        return str(valor) == texto
    if operador == "en":
        return str(valor) in texto.split("|")
    x = _num(valor)
    if x is None:
        return False
    return {">": x > umbral if umbral is not None else False, ">=": x >= umbral if umbral is not None else False,
            "<": x < umbral if umbral is not None else False, "<=": x <= umbral if umbral is not None else False,
            "entre": umbral <= x <= umbral_max if None not in (umbral, umbral_max) else False}[operador]


def _motivo(r, valor, p=None):
    if r["variable"] == "nivel_pa" and p is not None:          # mostrar los valores, no solo el nivel
        f = lambda v: "—" if _num(v) is None else f"{_num(v):g}"
        return f"PA {f(p.get('pas'))}/{f(p.get('pad'))} mmHg ({valor})"
    if r["operador"] in ("=", "en"):
        return f"{r['variable']} = {valor}"
    u = f"{r['umbral']:g}" + (f"–{r['umbral_max']:g}" if r["operador"] == "entre" else "")
    return f"{r['variable']} {float(valor):g} ({'en ' if r['operador'] == 'entre' else r['operador'] + ' '}{u})"


def _condicion(texto, p):
    """'dx_dm=SI' -> True si el paciente cumple; texto vacío -> None."""
    texto = (texto or "").strip()
    if not texto or "=" not in texto:
        return None
    v, val = texto.split("=", 1)
    return str(p.get(v.strip())) == val.strip()


def _excluida(r, p):
    """excepto_si: no aplicar si se cumple. solo_si: aplicar solo si se cumple."""
    return _condicion(r.get("excepto_si"), p) is True or _condicion(r.get("solo_si"), p) is False


def activar(paciente, reglas, categoria=None):
    """Todas las reglas que se cumplen (sin recortar), juntando las que tienen el mismo mensaje clave."""
    p = derivadas(paciente)
    if categoria:
        p["categoria"] = categoria
    activadas = {}
    for r in reglas:
        valor = p.get(r["variable"])
        if not _cumple(valor, r["operador"], r["umbral"], r["umbral_max"], r.get("valor_texto") or "") or _excluida(r, p):
            continue
        clave = r["recomendacion"]
        if clave in activadas:                                    # mismo mensaje (ej. C-01 y C-02): una sola tarjeta
            a = activadas[clave]
            a["reglas"].append(r["id_regla"]); a["motivos"].append(_motivo(r, valor, p))
            a["prioridad"] = min(a["prioridad"], r["prioridad"])
        else:
            activadas[clave] = {"indicacion": clave, "tipo": r["tipo"], "prioridad": r["prioridad"],
                                "dominio": r["dominio"], "reglas": [r["id_regla"]], "motivos": [_motivo(r, valor, p)],
                                "alerta": r["tipo"] == "derivación",
                                **{k: r.get(k, "") for k in CAMPOS_TARJETA}}
    return p, sorted(activadas.values(), key=lambda a: (not a["alerta"], a["prioridad"], a["tipo"]))


def resumir(lista, max_indicaciones=MAX_INDICACIONES):
    """Alertas siempre; luego prioridad 1; luego una por tipo; luego se completa por prioridad."""
    alertas = [a for a in lista if a["alerta"]]
    resto = [a for a in lista if not a["alerta"]]
    cupo = max(0, max_indicaciones - len(alertas))
    elegidas = [a for a in resto if a["prioridad"] == 1][:cupo]
    tipos = {a["tipo"] for a in elegidas}
    for a in resto:
        if len(elegidas) < cupo and a not in elegidas and a["tipo"] not in tipos:
            elegidas.append(a); tipos.add(a["tipo"])
    for a in resto:
        if len(elegidas) < cupo and a not in elegidas:
            elegidas.append(a)
    return alertas + sorted(elegidas, key=lambda a: (a["prioridad"], a["tipo"]))


def aplicar(paciente, reglas, categoria=None, max_indicaciones=MAX_INDICACIONES):
    """Lista de indicaciones (ya resumida) para un paciente. La usan la carga masiva y el Excel de salida."""
    return resumir(activar(paciente, reglas, categoria)[1], max_indicaciones)


def contexto(p, reglas_contexto):
    """Reglas 'Considere al conversar'. Las que dependen de algo que se completa en pantalla (ej. disposicion)
    se devuelven aparte como 'dinamicas', para que la interfaz las muestre al marcar esa opción."""
    fijas, dinamicas = [], []
    for x in reglas_contexto:
        if x["variable"] in p:
            if _cumple(p[x["variable"]], x["operador"], None, None, x["valor_texto"]):
                fijas.append(x)
        else:
            dinamicas.append(x)
    return fijas, dinamicas


def conversacion(paciente, reglas, reglas_contexto, categoria=None, max_indicaciones=MAX_INDICACIONES):
    """Todo lo que necesita la ficha: tarjetas de indicación + recuadro 'Considere al conversar'."""
    p, todas = activar(paciente, reglas, categoria)
    n_factores = len({i for a in todas if a["dominio"] in ("biomedico", "patologia") for i in a["reglas"]})
    p["factores_y_alto"] = "SI" if categoria == "Alto" and n_factores >= 3 else "NO"
    fijas, dinamicas = contexto(p, reglas_contexto)
    tarjetas = resumir(todas, max_indicaciones)
    # Sin factores alterados (solo la regla de su nivel Leve y, si corresponde, la de controles por edad):
    # no se muestran tarjetas ni se pide plan; basta el mensaje de mantener hábitos.
    sin_factores = categoria not in ("Moderado", "Alto") and all(a["dominio"] in ("semaforo", "demografico") for a in todas)
    return {"tarjetas": [] if sin_factores else tarjetas, "ocultas": 0 if sin_factores else len(todas) - len(tarjetas),
            "n_factores": n_factores, "sin_factores": sin_factores,
            "mensajes": [a["indicacion"] for a in todas] if sin_factores else [],
            "considere": fijas, "considere_dinamico": dinamicas}


if __name__ == "__main__":
    from motor_ecnt import Motor
    motor = Motor()
    pac = {"edad": 52, "sexo": "Mujer", "pas": 138, "pad": 86, "imc": 31.2, "cintura": 98, "glicemia": 112,
           "colesterol": 215, "fuma": "NO", "audit": 2, "escolaridad": "Básica completa", "ocupacion": "Dueña de casa",
           "estado_civil": "Casado(a) / conviviente", "prevision": "Fonasa B", "nacionalidad": "Chilena",
           "establecimiento": "CESFAM M. Á. Solar"}
    r = motor.calcular(pac)
    print(f"Riesgo {100 * r['probabilidad']:.1f} % -> {r['categoria']}\n")
    c = conversacion(pac, cargar_reglas(), cargar_contexto(), r["categoria"])
    for x in c["considere"]:
        print(f"CONSIDERE ({x['id_contexto']}): {x['considere']}")
    for a in c["tarjetas"]:
        print(f"\n[{a['tipo']}] {', '.join(a['reglas'])}  <- {', '.join(a['motivos'])}")
        print(f"  Pregunte: {a['pregunta_apertura']}\n  Explique: {a['indicacion']}")
        for k in ("opcion_1", "opcion_2", "opcion_3"):
            if a[k]:
                print(f"   - {a[k]}")
