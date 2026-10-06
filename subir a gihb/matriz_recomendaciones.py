"""
matriz_recomendaciones.py
==========================
Matriz de Reglas Clínicas del CDSS (punto 4 del alcance del proyecto).

Recibe el ScoreResult que entrega motor_riesgo.calcular_score() y devuelve
recomendaciones NO FARMACOLÓGICAS, en dos niveles:

    1. Por categoría de riesgo (Leve / Moderado / Alto): el mensaje general.
    2. Por cada variable alterada (detalle del score): un mensaje específico
       ligado a ESA variable, para que el médico entienda por qué se le
       sugiere cada cosa (esto es lo que después alimenta las "tarjetas de
       alertas" del dashboard).

Este módulo no calcula nada estadístico: son reglas fijas (si-entonces)
acordadas con tus profesores guía. Si alguna recomendación cambia, se edita
aquí, sin tocar motor_riesgo.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from motor_riesgo import CategoriaRiesgo, ScoreResult


@dataclass
class Recomendacion:
    origen: str  # "categoria" o el nombre del criterio que la disparó
    texto: str
    prioridad: str  # "info", "moderada", "alta"


# ---------------------------------------------------------------------------
# 1. Recomendaciones generales por categoría de riesgo
# ---------------------------------------------------------------------------

_RECOMENDACIONES_CATEGORIA = {
    CategoriaRiesgo.LEVE: [
        ("Mantener hábitos de alimentación saludable y actividad física regular.", "info"),
        ("Reforzar educación preventiva en el próximo control EMPAM.", "info"),
    ],
    CategoriaRiesgo.MODERADO: [
        ("Educar en dieta DASH (reducción de sodio, más frutas/verduras/lácteos bajos en grasa).", "moderada"),
        ("Indicar pauta de actividad física: mínimo 150 min/semana de ejercicio aeróbico moderado.", "moderada"),
        ("Programar control de seguimiento en un plazo no mayor a 6 meses.", "moderada"),
    ],
    CategoriaRiesgo.ALTO: [
        ("Derivación PRIORITARIA a nutricionista.", "alta"),
        ("Evaluar ingreso a programa Vida Sana.", "alta"),
        ("Reforzar educación en dieta DASH y pauta de ejercicio supervisado.", "alta"),
        ("Programar control médico de seguimiento en un plazo breve (sugerido: 30 días).", "alta"),
    ],
}

# ---------------------------------------------------------------------------
# 2. Recomendaciones específicas por variable alterada
#    (la llave debe coincidir con las llaves que usa motor_riesgo.py en
#    ScoreResult.detalle)
# ---------------------------------------------------------------------------

_RECOMENDACIONES_CRITERIO = {
    "perimetro_cintura_riesgo": (
        "Perímetro de cintura sobre el umbral de riesgo: indicar pauta de "
        "ejercicio aeróbico y de fortalecimiento orientada a reducción de "
        "grasa abdominal.",
        "moderada",
    ),
    "pas_mayor_140": (
        "Presión arterial sistólica elevada: intensificar control de PA y "
        "evaluar necesidad de derivación cardiovascular según norma local.",
        "alta",
    ),
    "pad_mayor_90": (
        "Presión arterial diastólica elevada: intensificar control de PA y "
        "evaluar necesidad de derivación cardiovascular según norma local.",
        "alta",
    ),
    "colesterol_200_239": (
        "Colesterol total límite-alto: educar en dieta DASH y control de "
        "perfil lipídico en próximo control.",
        "moderada",
    ),
    "colesterol_240_o_mas": (
        "Colesterol total alto: derivar a nutricionista y reforzar dieta "
        "DASH; considerar evaluación por médico según norma local.",
        "alta",
    ),
    "ocupacion_duena_de_casa": (
        "Ocupación dueña de casa: ofrecer actividad física grupal/comunitaria "
        "(ej. programa Vida Sana) como estrategia de adherencia.",
        "info",
    ),
    "prais": (
        "Paciente perteneciente al programa PRAIS: verificar acceso vigente "
        "a beneficios y continuidad de atención asociada.",
        "info",
    ),
}


def generar_recomendaciones(resultado: ScoreResult) -> List[Recomendacion]:
    """
    Construye la lista de recomendaciones para un resultado de score.

    Primero agrega las recomendaciones generales de la categoría de riesgo,
    y luego agrega una recomendación específica por cada variable que sumó
    puntos en el detalle (si esa variable tiene una regla asociada).
    """
    recomendaciones: List[Recomendacion] = [
        Recomendacion(origen="categoria", texto=texto, prioridad=prioridad)
        for texto, prioridad in _RECOMENDACIONES_CATEGORIA[resultado.categoria]
    ]

    for criterio in resultado.detalle:
        if criterio in _RECOMENDACIONES_CRITERIO:
            texto, prioridad = _RECOMENDACIONES_CRITERIO[criterio]
            recomendaciones.append(
                Recomendacion(origen=criterio, texto=texto, prioridad=prioridad)
            )

    return recomendaciones


if __name__ == "__main__":
    # Prueba rápida e independiente, sin necesidad de la base de datos.
    from motor_riesgo import calcular_score

    paciente_alto_riesgo = {
        "perimetro_cintura_riesgo": True,
        "pas_mayor_140": True,
        "pad_mayor_90": True,
        "colesterol_total_mgdl": 245,
        "edad": 55,
        "sexo": "mujer",
        "estado_civil": "casado",
        "nacionalidad_chilena": True,
        "ocupacion": "duena_de_casa",
        "nivel_educacional": "basica_incompleta",
        "prevision": "fonasa_b",
        "prais": True,
        "establecimiento": "cesfam_miguel_solar",
    }

    resultado = calcular_score(paciente_alto_riesgo)
    print(f"Categoría: {resultado.categoria.value} ({resultado.puntaje_total} pts)\n")
    print("Recomendaciones:")
    for r in generar_recomendaciones(resultado):
        print(f"  [{r.prioridad.upper():8s}] ({r.origen}) {r.texto}")
