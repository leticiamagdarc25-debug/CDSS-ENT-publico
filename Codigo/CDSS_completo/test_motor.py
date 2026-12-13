"""
test_motor.py — Pruebas automáticas del motor (caja negra con casos de resultado conocido)
Uso:  pip install pytest   y luego   python -m pytest -v
"""
import math

import pytest

from motor_ecnt import Motor

motor = Motor("modelo_ecnt_nucleo.json")
PROMEDIO = {v: p["media"] for v, p in motor.numericas.items()} | {"sexo": "Hombre"}


def test_paciente_promedio_da_el_intercepto():
    """Valores = media del entrenamiento y categoría de referencia -> todos los z = 0 -> logit = β₀."""
    r = motor.calcular(PROMEDIO)
    assert r["logit"] == pytest.approx(motor.m["intercepto"], abs=1e-12)
    assert r["probabilidad"] == pytest.approx(1 / (1 + math.exp(-motor.m["intercepto"])))


def test_formula_a_mano():
    """Un solo cambio: PAS = media + 1 DE -> el logit sube exactamente β_PAS."""
    p = dict(PROMEDIO, pas=PROMEDIO["pas"] + motor.numericas["pas"]["desv"])
    r = motor.calcular(p)
    assert r["logit"] - motor.m["intercepto"] == pytest.approx(motor.numericas["pas"]["beta"])


def test_mujer_suma_su_beta():
    r = motor.calcular(dict(PROMEDIO, sexo="Mujer"))
    assert r["logit"] - motor.m["intercepto"] == pytest.approx(motor.categoricas["sexo"]["betas"]["Mujer"])


@pytest.mark.parametrize("var", ["edad", "pas", "pad", "imc", "cintura", "glicemia"])
def test_mas_factor_mas_riesgo(var):
    """Coherencia clínica: subir cualquier variable del núcleo no puede bajar el riesgo."""
    bajo = motor.calcular(PROMEDIO)["probabilidad"]
    alto = motor.calcular(dict(PROMEDIO, **{var: PROMEDIO[var] * 1.1}))["probabilidad"]
    assert alto >= bajo


def test_falta_un_dato_no_calcula():
    r = motor.calcular(dict(PROMEDIO, cintura=None))
    assert not r["calculable"] and "cintura" in r["motivo"]


def test_centinela_999_no_calcula():
    r = motor.calcular(dict(PROMEDIO, pas=999))
    assert not r["calculable"] and "fuera de rango" in r["motivo"]


@pytest.mark.parametrize("prob,esperado", [(0.0999, "Leve"), (0.10, "Moderado"), (0.2999, "Moderado"), (0.30, "Alto")])
def test_cortes_del_semaforo_en_el_limite(prob, esperado):
    assert motor.categoria(prob) == esperado


def test_sexo_abreviado():
    assert motor.calcular(dict(PROMEDIO, sexo="F"))["logit"] == motor.calcular(dict(PROMEDIO, sexo="Mujer"))["logit"]


def test_categoria_desconocida_no_calcula():
    """'M' es ambiguo (mujer o masculino): el motor se niega a adivinar."""
    assert not motor.calcular(dict(PROMEDIO, sexo="M"))["calculable"]


@pytest.mark.parametrize("sexo", ["Intersexual", "No informado", "Desconocido", None, ""])
def test_sexo_no_binario_si_calcula_y_queda_entre_hombre_y_mujer(sexo):
    """Intersexual / No informado / Desconocido: no se pierde al paciente; riesgo en el punto medio, con rango."""
    m = Motor("modelo_ecnt_nucleo_social.json")
    base = {"edad": 52, "pas": 138, "pad": 86, "imc": 31.2, "cintura": 98, "glicemia": 112,
            "escolaridad": "Básica completa", "ocupacion": "Dueña de casa", "estado_civil": "Casado(a) / conviviente",
            "prevision": "Fonasa B", "nacionalidad": "Chilena", "establecimiento": "CESFAM M. Á. Solar"}
    h, mu, x = (m.calcular(dict(base, sexo=s)) for s in ("Hombre", "Mujer", sexo))
    assert x["calculable"]
    assert min(h["probabilidad"], mu["probabilidad"]) < x["probabilidad"] < max(h["probabilidad"], mu["probabilidad"])
    assert x["rango"] == pytest.approx(sorted([h["probabilidad"], mu["probabilidad"]]))
    assert x["nota"]
