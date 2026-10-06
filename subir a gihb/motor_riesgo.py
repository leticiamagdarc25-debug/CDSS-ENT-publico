"""
motor_riesgo.py
================
Motor de cálculo predictivo del CDSS (PoC - Ing. Civil Biomédica, U. de Valparaíso).

Traduce a Python el modelo de regresión logística Stepwise desarrollado
originalmente en R (AUC = 0.768) para la estratificación de riesgo de
Enfermedades Crónicas No Transmisibles (ECNT) en la cohorte EMPAM.

El modelo es un score aditivo fijo (0 a 24 puntos). Este módulo NO reajusta
coeficientes ni recalcula regresiones: solo aplica las reglas de puntaje ya
validadas estadísticamente.

Categorías de riesgo:
    Leve      : 0  - 8  puntos
    Moderado  : 9  - 16 puntos
    Alto      : 17 - 24 puntos

Uso rápido:
    resultado = calcular_score(datos_paciente_dict)
    print(resultado.puntaje_total, resultado.categoria.value)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional
import json


# ---------------------------------------------------------------------------
# 1. Valores categóricos válidos para cada determinante
# ---------------------------------------------------------------------------
# Se usan Enum (en vez de strings sueltos) para que un typo en el dato de
# entrada falle de inmediato con un error claro, en lugar de sumar 0 puntos
# silenciosamente por no reconocer el valor. Esto es crítico en software
# clínico: un puntaje mal calculado por un dato malformado no debe pasar
# desapercibido.

class Sexo(str, Enum):
    MUJER = "mujer"
    HOMBRE = "hombre"


class EstadoCivil(str, Enum):
    SOLTERO = "soltero"
    CASADO = "casado"
    VIUDO = "viudo"
    CONVIVIENTE = "conviviente"
    SEPARADO = "separado"
    ANULADO = "anulado"
    OTRO = "otro"


class Ocupacion(str, Enum):
    DUENA_DE_CASA = "duena_de_casa"
    REMUNERADO_INDEPENDIENTE = "remunerado_independiente"
    REMUNERADO_DEPENDIENTE = "remunerado_dependiente"
    CESANTE = "cesante"
    JUBILADO = "jubilado"
    ESTUDIANTE = "estudiante"
    OTRO = "otro"


class NivelEducacional(str, Enum):
    NINGUNA = "ninguna"
    BASICA_INCOMPLETA = "basica_incompleta"
    BASICA_COMPLETA = "basica_completa"
    MEDIA_INCOMPLETA = "media_incompleta"
    MEDIA_COMPLETA = "media_completa"
    SUPERIOR = "superior"


class Prevision(str, Enum):
    FONASA_A = "fonasa_a"
    FONASA_B = "fonasa_b"
    FONASA_C = "fonasa_c"
    FONASA_D = "fonasa_d"
    ISAPRE = "isapre"
    NINGUNA = "ninguna"
    OTRA = "otra"


class Establecimiento(str, Enum):
    CESFAM_MIGUEL_SOLAR = "cesfam_miguel_solar"
    PSR_ABRANTES = "psr_abrantes"
    PSR_PINTUEL = "psr_pintuel"
    OTRO = "otro"


class CategoriaRiesgo(str, Enum):
    LEVE = "Riesgo Leve"
    MODERADO = "Riesgo Moderado"
    ALTO = "Riesgo Alto"


class DatoInvalidoError(ValueError):
    """Se lanza cuando un campo llega con un valor no reconocido por el modelo."""


# ---------------------------------------------------------------------------
# 2. Tabla de puntajes (única fuente de verdad -> fácil de auditar vs. el
#    modelo en R si los profesores guía ajustan algún peso)
# ---------------------------------------------------------------------------

PESOS = {
    # Factores clínicos
    "perimetro_cintura_riesgo": 4,
    "pas_mayor_140": 3,
    "pad_mayor_90": 3,
    "colesterol_200_239": 1,
    "colesterol_240_o_mas": 1,
    # Determinantes biosociales / demográficos
    "edad_40_49": 1,
    "edad_50_59": 3,
    "sexo_mujer": 2,
    "estado_civil_casado": 1,
    "estado_civil_viudo": 1,
    "nacionalidad_chilena": 1,
    # Determinantes socioeconómicos / estructurales
    "ocupacion_duena_de_casa": 2,
    "ocupacion_remunerado_independiente": 1,
    "educacion_basica_completa": 1,
    "educacion_basica_incompleta": 1,
    "educacion_media_incompleta": 1,
    "prevision_fonasa_b": 1,
    "prais": 1,
    "establecimiento_miguel_solar": 1,
    "establecimiento_abrantes": 1,
    "establecimiento_pintuel": 1,
}

PUNTAJE_MAXIMO_TEORICO = 24  # 4+3+3+1+3+2+1+1+2+1+1+1+1 (ver docstring de test)


# ---------------------------------------------------------------------------
# 3. Estructura de entrada y de salida
# ---------------------------------------------------------------------------

@dataclass
class PacienteInput:
    """
    Datos mínimos que el motor necesita para un paciente.

    Los tres factores clínicos "de umbral" (perímetro de cintura, PAS, PAD)
    se reciben ya evaluados como booleano (Sí/No), porque esa evaluación
    depende de puntos de corte por sexo (ej. perímetro de cintura de riesgo
    es >=90 cm en hombres y >=80 cm en mujeres) que deben decidirse en el
    box clínico o en el ETL de datos, no dentro del motor de score.
    """
    # Factores clínicos
    perimetro_cintura_riesgo: bool
    pas_mayor_140: bool
    pad_mayor_90: bool
    colesterol_total_mgdl: Optional[float] = None

    # Determinantes biosociales / demográficos
    edad: int = 0
    sexo: Sexo = Sexo.HOMBRE
    estado_civil: EstadoCivil = EstadoCivil.OTRO
    nacionalidad_chilena: bool = True

    # Determinantes socioeconómicos / estructurales
    ocupacion: Ocupacion = Ocupacion.OTRO
    nivel_educacional: NivelEducacional = NivelEducacional.NINGUNA
    prevision: Prevision = Prevision.NINGUNA
    prais: bool = False
    establecimiento: Establecimiento = Establecimiento.OTRO

    @classmethod
    def from_dict(cls, datos: Dict[str, Any]) -> "PacienteInput":
        """Construye y valida un PacienteInput a partir de un dict/JSON plano."""

        def _enum(campo: str, enum_cls, default):
            valor = datos.get(campo, default.value if default is not None else None)
            if valor is None:
                return default
            try:
                return enum_cls(str(valor).strip().lower())
            except ValueError:
                validos = [e.value for e in enum_cls]
                raise DatoInvalidoError(
                    f"Valor inválido para '{campo}': {valor!r}. "
                    f"Valores aceptados: {validos}"
                )

        try:
            return cls(
                perimetro_cintura_riesgo=bool(datos["perimetro_cintura_riesgo"]),
                pas_mayor_140=bool(datos["pas_mayor_140"]),
                pad_mayor_90=bool(datos["pad_mayor_90"]),
                colesterol_total_mgdl=datos.get("colesterol_total_mgdl"),
                edad=int(datos.get("edad", 0)),
                sexo=_enum("sexo", Sexo, Sexo.HOMBRE),
                estado_civil=_enum("estado_civil", EstadoCivil, EstadoCivil.OTRO),
                nacionalidad_chilena=bool(datos.get("nacionalidad_chilena", True)),
                ocupacion=_enum("ocupacion", Ocupacion, Ocupacion.OTRO),
                nivel_educacional=_enum(
                    "nivel_educacional", NivelEducacional, NivelEducacional.NINGUNA
                ),
                prevision=_enum("prevision", Prevision, Prevision.NINGUNA),
                prais=bool(datos.get("prais", False)),
                establecimiento=_enum(
                    "establecimiento", Establecimiento, Establecimiento.OTRO
                ),
            )
        except KeyError as e:
            raise DatoInvalidoError(f"Falta el campo obligatorio: {e.args[0]}") from e


@dataclass
class ScoreResult:
    """Resultado del cálculo: puntaje, categoría y el detalle de qué suma qué."""
    puntaje_total: int
    categoria: CategoriaRiesgo
    detalle: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "puntaje_total": self.puntaje_total,
            "categoria": self.categoria.value,
            "detalle": self.detalle,
        }


# ---------------------------------------------------------------------------
# 4. Reglas de bucketing (edad y colesterol llegan como número, no como
#    booleano, porque es más natural para quien integra el motor con la BD)
# ---------------------------------------------------------------------------

def _puntos_edad(edad: int) -> Dict[str, int]:
    if 40 <= edad <= 49:
        return {"edad_40_49": PESOS["edad_40_49"]}
    if 50 <= edad <= 59:
        return {"edad_50_59": PESOS["edad_50_59"]}
    return {}


def _puntos_colesterol(colesterol_mgdl: Optional[float]) -> Dict[str, int]:
    if colesterol_mgdl is None:
        return {}
    if 200 <= colesterol_mgdl <= 239:
        return {"colesterol_200_239": PESOS["colesterol_200_239"]}
    if colesterol_mgdl >= 240:
        return {"colesterol_240_o_mas": PESOS["colesterol_240_o_mas"]}
    return {}


def evaluar_perimetro_cintura(sexo: Sexo, perimetro_cm: float) -> bool:
    """
    Helper opcional: reproduce el corte usado en la cohorte EMPAM de Paine
    (hombre >= 90 cm, mujer >= 80 cm). Úsalo si en tu ETL solo tienes el
    valor en cm y no el booleano ya evaluado.
    """
    umbral = 90 if sexo == Sexo.HOMBRE else 80
    return perimetro_cm >= umbral


def _categorizar(puntaje: int) -> CategoriaRiesgo:
    if puntaje <= 8:
        return CategoriaRiesgo.LEVE
    if puntaje <= 16:
        return CategoriaRiesgo.MODERADO
    return CategoriaRiesgo.ALTO


# ---------------------------------------------------------------------------
# 5. Función principal
# ---------------------------------------------------------------------------

def calcular_score(datos: Dict[str, Any]) -> ScoreResult:
    """
    Calcula el score de riesgo ECNT y su categoría a partir de los datos
    de un paciente.

    Parameters
    ----------
    datos : dict
        Diccionario (o JSON ya deserializado) con los campos descritos en
        PacienteInput. Campos obligatorios: perimetro_cintura_riesgo,
        pas_mayor_140, pad_mayor_90. El resto tiene valores por defecto
        neutros (0 puntos) si no se informan.

    Returns
    -------
    ScoreResult
        puntaje_total (int, 0-24), categoria (CategoriaRiesgo) y detalle
        (dict con cada criterio que efectivamente sumó puntos: útil para
        que el frontend muestre "por qué" salió ese puntaje).

    Raises
    ------
    DatoInvalidoError
        Si falta un campo obligatorio o si un campo categórico trae un
        valor no reconocido por el modelo.
    """
    p = PacienteInput.from_dict(datos)
    detalle: Dict[str, int] = {}

    # --- Factores clínicos ---
    if p.perimetro_cintura_riesgo:
        detalle["perimetro_cintura_riesgo"] = PESOS["perimetro_cintura_riesgo"]
    if p.pas_mayor_140:
        detalle["pas_mayor_140"] = PESOS["pas_mayor_140"]
    if p.pad_mayor_90:
        detalle["pad_mayor_90"] = PESOS["pad_mayor_90"]
    detalle.update(_puntos_colesterol(p.colesterol_total_mgdl))

    # --- Determinantes biosociales / demográficos ---
    detalle.update(_puntos_edad(p.edad))
    if p.sexo == Sexo.MUJER:
        detalle["sexo_mujer"] = PESOS["sexo_mujer"]
    if p.estado_civil == EstadoCivil.CASADO:
        detalle["estado_civil_casado"] = PESOS["estado_civil_casado"]
    elif p.estado_civil == EstadoCivil.VIUDO:
        detalle["estado_civil_viudo"] = PESOS["estado_civil_viudo"]
    if p.nacionalidad_chilena:
        detalle["nacionalidad_chilena"] = PESOS["nacionalidad_chilena"]

    # --- Determinantes socioeconómicos / estructurales ---
    if p.ocupacion == Ocupacion.DUENA_DE_CASA:
        detalle["ocupacion_duena_de_casa"] = PESOS["ocupacion_duena_de_casa"]
    elif p.ocupacion == Ocupacion.REMUNERADO_INDEPENDIENTE:
        detalle["ocupacion_remunerado_independiente"] = PESOS[
            "ocupacion_remunerado_independiente"
        ]

    if p.nivel_educacional == NivelEducacional.BASICA_COMPLETA:
        detalle["educacion_basica_completa"] = PESOS["educacion_basica_completa"]
    elif p.nivel_educacional == NivelEducacional.BASICA_INCOMPLETA:
        detalle["educacion_basica_incompleta"] = PESOS["educacion_basica_incompleta"]
    elif p.nivel_educacional == NivelEducacional.MEDIA_INCOMPLETA:
        detalle["educacion_media_incompleta"] = PESOS["educacion_media_incompleta"]

    if p.prevision == Prevision.FONASA_B:
        detalle["prevision_fonasa_b"] = PESOS["prevision_fonasa_b"]

    if p.prais:
        detalle["prais"] = PESOS["prais"]

    if p.establecimiento == Establecimiento.CESFAM_MIGUEL_SOLAR:
        detalle["establecimiento_miguel_solar"] = PESOS["establecimiento_miguel_solar"]
    elif p.establecimiento == Establecimiento.PSR_ABRANTES:
        detalle["establecimiento_abrantes"] = PESOS["establecimiento_abrantes"]
    elif p.establecimiento == Establecimiento.PSR_PINTUEL:
        detalle["establecimiento_pintuel"] = PESOS["establecimiento_pintuel"]

    puntaje_total = sum(detalle.values())
    return ScoreResult(
        puntaje_total=puntaje_total,
        categoria=_categorizar(puntaje_total),
        detalle=detalle,
    )


def calcular_score_desde_json(json_str: str) -> ScoreResult:
    """Conveniencia: igual que calcular_score pero recibe un string JSON."""
    return calcular_score(json.loads(json_str))


# ---------------------------------------------------------------------------
# 6. Script de prueba interactivo
# ---------------------------------------------------------------------------

def _imprimir_resultado(nombre_caso: str, datos: Dict[str, Any]) -> None:
    print(f"\n{'=' * 60}")
    print(f"CASO: {nombre_caso}")
    print(f"{'=' * 60}")
    print("Datos de entrada:")
    for k, v in datos.items():
        print(f"  - {k}: {v}")

    try:
        resultado = calcular_score(datos)
    except DatoInvalidoError as e:
        print(f"\n[ERROR] Dato inválido: {e}")
        return

    print("\nResultado:")
    print(f"  Puntaje total : {resultado.puntaje_total} / {PUNTAJE_MAXIMO_TEORICO}")
    print(f"  Categoría     : {resultado.categoria.value}")
    print("  Detalle de puntos que sumaron:")
    if resultado.detalle:
        for criterio, puntos in resultado.detalle.items():
            print(f"    + {puntos} pt(s)  <- {criterio}")
    else:
        print("    (ningún criterio sumó puntos)")


if __name__ == "__main__":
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

    paciente_riesgo_leve = {
        "perimetro_cintura_riesgo": False,
        "pas_mayor_140": False,
        "pad_mayor_90": False,
        "colesterol_total_mgdl": 180,
        "edad": 35,
        "sexo": "hombre",
        "estado_civil": "soltero",
        "nacionalidad_chilena": True,
        "ocupacion": "remunerado_dependiente",
        "nivel_educacional": "superior",
        "prevision": "isapre",
        "prais": False,
        "establecimiento": "otro",
    }

    _imprimir_resultado("Paciente A - esperado ALTO riesgo", paciente_alto_riesgo)
    _imprimir_resultado("Paciente B - esperado riesgo LEVE", paciente_riesgo_leve)

    # Ejemplo de un dato inválido, para mostrar que el motor falla fuerte
    # (fail-fast) en vez de sumar 0 puntos silenciosamente.
    _imprimir_resultado(
        "Paciente C - dato con typo (demuestra validación)",
        {
            "perimetro_cintura_riesgo": True,
            "pas_mayor_140": False,
            "pad_mayor_90": False,
            "sexo": "femenino",  # valor inválido a propósito (debería ser "mujer")
        },
    )

    print(f"\n{'=' * 60}")
    print("Fin de las pruebas. El motor está listo para integrarse a SQLite.")
    print(f"{'=' * 60}\n")