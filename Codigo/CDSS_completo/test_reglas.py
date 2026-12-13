"""test_reglas.py — Pruebas de la Matriz de indicaciones v4 y del plan acordado.  Uso: python -m pytest -v"""
import shutil
import sqlite3
from pathlib import Path

import motor_reglas
from motor_reglas import (MAX_INDICACIONES, aplicar, cargar_contexto, cargar_reglas, conversacion, derivadas,
                          nivel_audit)

R, X = cargar_reglas(), cargar_contexto()
BASE = {"edad": 30, "sexo": "Hombre", "pas": 115, "pad": 70, "imc": 23, "cintura": 85, "glicemia": 90,
        "escolaridad": "Media o más", "ocupacion": "Estudiante", "prevision": "Fonasa D / Isapre / otra",
        "nacionalidad": "Chilena", "establecimiento": "CESFAM R. Moya"}


def reglas(p, cat="Leve"):
    return [i for a in aplicar(p, R, cat) for i in a["reglas"]]


def test_matriz_v5_completa():
    assert len(R) == 27 and len(X) == 8          # X-09 desactivada: se quitó "disposición al cambio"
    assert all(r["pregunta_apertura"] and r["recomendacion"] for r in R)


def test_paciente_sin_factores_no_muestra_tarjetas():
    c = conversacion(BASE, R, X, "Leve")
    assert c["sin_factores"] and c["tarjetas"] == [] and c["mensajes"]


def test_presion_sobre_lo_recomendado_una_sola_tarjeta():
    t = [a for a in conversacion(dict(BASE, pas=138, pad=86), R, X, "Moderado")["tarjetas"] if "C-01" in a["reglas"]]
    assert len(t) == 1 and t[0]["opcion_1"] == "Sacar el salero de la mesa." and "PA 138/86" in t[0]["motivos"][0]
    assert "C-01" not in reglas(dict(BASE, pas=138, dx_hta="SI"))          # con HTA lo cubre P-01


def test_niveles_de_presion_circular_2023():
    assert "A-01" in reglas(dict(BASE, pas=185, pad=100)) and "A-03" not in reglas(dict(BASE, pas=185, pad=100))
    assert "A-01" in reglas(dict(BASE, pas=150, pad=112))
    assert "A-02" in reglas(dict(BASE, pas=190, dx_hta="SI")) and "A-01" not in reglas(dict(BASE, pas=190, dx_hta="SI"))
    assert "A-03" in reglas(dict(BASE, pas=150)) and "A-03" not in reglas(dict(BASE, pas=150, dx_hta="SI"))
    assert derivadas(dict(BASE, pas=131, pad=70))["nivel_pa"] == "Sobre lo recomendado"
    assert derivadas(dict(BASE, pas=130, pad=80))["nivel_pa"] == "Normal"


def test_actividad_fisica_para_presion_elevada():
    assert "C-02" in reglas(dict(BASE, pas=138, pad=86))                    # sobre lo recomendado
    assert "C-02" in reglas(dict(BASE, pas=150, dx_hta="SI"))               # elevada, con HTA
    assert "C-02" not in reglas(dict(BASE, pas=185, pad=100))               # ≥ 180/110: primero evaluación médica
    assert "C-02" not in reglas(BASE)
    t = [a for a in aplicar(dict(BASE, pas=150), R, "Leve") if "C-02" in a["reglas"]][0]
    assert "pared" in t["opcion_2"] and "Edwards" in t["fuente"]


def test_hta_con_criterio_130_solo_en_diabetes():
    assert "A-04" in reglas(dict(BASE, pas=135, dx_dm="SI"))
    assert "A-04" not in reglas(dict(BASE, pas=135))                        # solo_si dx_dm=SI
    assert "A-04" not in reglas(dict(BASE, pas=135, dx_dm="SI", dx_hta="SI"))


def test_glicemia_muy_alta_y_erc_y_multimorbilidad():
    assert "A-06" in reglas(dict(BASE, glicemia=320)) and "A-05" not in reglas(dict(BASE, glicemia=320))
    assert "A-05" in reglas(dict(BASE, glicemia=130)) and "A-05" not in reglas(dict(BASE, glicemia=130, dx_dm="SI"))
    p04 = [a for a in aplicar(dict(BASE, dx_erc="SI"), R, "Leve") if "P-04" in a["reglas"]][0]
    assert "PSCV" in p04["derivacion"]
    assert "P-06" in reglas(dict(BASE, dx_hta="SI", dx_dm="SI")) and "P-06" not in reglas(dict(BASE, dx_hta="SI"))


def test_cintura_guia_emp_94_en_hombres():
    assert "C-03" not in reglas(dict(BASE, cintura=92))
    assert "C-03" in reglas(dict(BASE, cintura=95))
    assert derivadas(dict(BASE, sexo="Mujer", cintura=80))["cintura_riesgo"] == "SI"
    assert derivadas(dict(BASE, sexo="Desconocido", cintura=85))["cintura_riesgo"] == "SI"


def test_audit_por_sexo_y_edad():
    assert "C-09" in reglas(dict(BASE, sexo="Mujer", audit=7))
    assert "C-09" not in reglas(dict(BASE, sexo="Hombre", audit=7))
    assert "A-07" in reglas(dict(BASE, audit=16)) and "C-09" not in reglas(dict(BASE, audit=16))
    assert nivel_audit(6, "Hombre", 17) == "Riesgo" and nivel_audit(5, "Mujer", 17) == "Bajo riesgo"


def test_alerta_hta_y_excepcion_si_ya_tiene_hta():
    assert "A-03" in reglas(dict(BASE, pas=150))
    assert "A-03" not in reglas(dict(BASE, pas=150, dx_hta="SI"))


def test_alertas_siempre_y_maximo_6():
    p = dict(BASE, edad=60, pas=160, pad=95, glicemia=140, imc=34, cintura=110, colesterol=260, fuma="SI", audit=18,
             salud_mental="SI")
    c = conversacion(p, R, X, "Alto")
    alertas = [a for a in c["tarjetas"] if a["alerta"]]
    assert {i for a in alertas for i in a["reglas"]} >= {"A-03", "A-05", "A-07"}
    assert len(c["tarjetas"]) == max(MAX_INDICACIONES, len(alertas)) and c["ocultas"] > 0
    assert any(x["id_contexto"] == "X-08" for x in c["considere"])          # Alto + 3 o más factores


def test_contexto_social():
    p = dict(BASE, escolaridad="Básica completa", ocupacion="Dueña de casa", prevision="Fonasa A",
             nacionalidad="Extranjera", establecimiento="PSR Pintué", pas=138)
    c = conversacion(p, R, X, "Moderado")
    assert {x["id_contexto"] for x in c["considere"]} == {"X-01", "X-02", "X-04", "X-05", "X-06"}
    assert c["considere_dinamico"] == []


def test_cambiar_texto_del_csv_cambia_la_indicacion(tmp_path):
    copia = tmp_path / "reglas.csv"
    texto = (motor_reglas.CARPETA / "reglas_clinicas.csv").read_text(encoding="utf-8-sig")
    copia.write_text(texto.replace("Sacar el salero de la mesa.", "Probar sin salero una semana."), encoding="utf-8")
    t = [a for a in aplicar(dict(BASE, pas=138), cargar_reglas(copia), "Leve") if "C-01" in a["reglas"]][0]
    assert t["opcion_1"] == "Probar sin salero una semana."


def test_plan_guarda_y_no_borra_los_anteriores(tmp_path, monkeypatch):
    import servicio_cdss
    bd = tmp_path / "prueba.db"
    monkeypatch.setattr(servicio_cdss, "BD", bd)
    con = sqlite3.connect(bd)
    con.executescript((servicio_cdss.CARPETA / "schema.sql").read_text(encoding="utf-8"))
    servicio_cdss.guardar_matriz(con)
    con.execute("INSERT INTO pacientes (id_paciente, sexo) VALUES ('P-1', 'Mujer')")
    con.commit(); con.close()
    plan = {"id_paciente": "P-1", "disposicion": "Lo está pensando", "barreras": ["Tiempo"], "meta": "Caminar",
            "confianza": 8, "indicaciones": [
                {"id_regla": "C-01", "decision": "Acordada", "opcion_elegida": 2,
                 "texto_acordado": "Cambiar pan, cecinas, caldos en cubo y snacks por opciones con menos sal."},
                {"id_regla": "C-04", "decision": "No por ahora"}]}
    servicio_cdss.guardar_plan(plan)
    servicio_cdss.guardar_plan(dict(plan, meta="Caminar 20 min"))
    planes = servicio_cdss.planes_paciente("P-1")
    assert len(planes) == 2
    d = {i["id_regla"]: i for i in planes[0]["indicaciones"]}
    assert d["C-01"]["opcion_elegida"] == 2 and d["C-04"]["decision"] == "No por ahora"
    try:
        servicio_cdss.guardar_plan(dict(plan, indicaciones=[{"id_regla": "C-04", "decision": "Acordada"}]))
        assert False, "debió pedir la opción acordada"
    except ValueError:
        pass
