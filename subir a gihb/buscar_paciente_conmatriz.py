"""
buscar_paciente.py
===================
Punto de entrada para el médico: ingresa un RUT y el programa muestra
el score de riesgo ECNT del paciente, calculado con motor_riesgo.py sobre
su control más reciente en cdss.db.

Flujo (así es como se conectan las piezas que hemos armado):

    RUT ingresado
        -> tabla 'identificacion'  (busca id_paciente)
        -> tabla 'controles'       (trae el control más reciente de ese id)
        -> motor_riesgo.calcular_score(...)
        -> se imprime puntaje + categoría + detalle

Ejecútalo con:  python buscar_paciente.py
"""

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from motor_riesgo import calcular_score, DatoInvalidoError, PUNTAJE_MAXIMO_TEORICO
from matriz_recomendaciones import generar_recomendaciones

# cdss.db debe estar en la MISMA carpeta que este archivo. Usar la carpeta
# del script (en vez de una ruta fija) es lo que permite que esto funcione
# igual en este entorno, en tu PC, o en la carpeta de cualquier compañero.
DB_PATH = Path(__file__).resolve().parent / "cdss.db"


def _limpiar_rut(rut_texto: str) -> str:
    """Deja solo los dígitos del RUT (sin puntos, sin guión, sin dv)."""
    return re.sub(r"[^0-9]", "", rut_texto.split("-")[0])


def buscar_id_paciente_por_rut(con: sqlite3.Connection, rut_texto: str) -> Optional[str]:
    rut_limpio = _limpiar_rut(rut_texto)
    if not rut_limpio:
        return None
    fila = con.execute(
        "SELECT id_paciente FROM identificacion WHERE rut = ?",
        (int(rut_limpio),),
    ).fetchone()
    return fila[0] if fila else None


def obtener_control_mas_reciente(
    con: sqlite3.Connection, id_paciente: str
) -> Optional[Dict[str, Any]]:
    con.row_factory = sqlite3.Row
    fila = con.execute(
        """
        SELECT * FROM controles
        WHERE id_paciente = ?
        ORDER BY fecha_atencion DESC
        LIMIT 1
        """,
        (id_paciente,),
    ).fetchone()
    return dict(fila) if fila else None


def control_a_datos_motor(control: Dict[str, Any]) -> Dict[str, Any]:
    """Traduce una fila de la tabla 'controles' al dict que espera
    motor_riesgo.calcular_score(). Las columnas ya vienen normalizadas
    desde construir_bd.py, así que aquí solo se hace el 'empaque'."""
    return {
        "perimetro_cintura_riesgo": bool(control["perimetro_cintura_riesgo"]),
        "pas_mayor_140": bool(control["pas_mayor_140"]),
        "pad_mayor_90": bool(control["pad_mayor_90"]),
        "colesterol_total_mgdl": control["colesterol_total_mgdl"],
        "edad": control["edad"],
        "sexo": control["sexo"],
        "estado_civil": control["estado_civil"],
        "nacionalidad_chilena": bool(control["nacionalidad_chilena"]),
        "ocupacion": control["ocupacion"],
        "nivel_educacional": control["nivel_educacional"],
        "prevision": control["prevision"],
        "prais": bool(control["prais"]),
        "establecimiento": control["establecimiento"],
    }


def consultar_por_rut(rut_texto: str) -> None:
    con = sqlite3.connect(DB_PATH)
    try:
        id_paciente = buscar_id_paciente_por_rut(con, rut_texto)
        if id_paciente is None:
            print(f"No se encontró ningún paciente con RUT {rut_texto}.")
            return

        control = obtener_control_mas_reciente(con, id_paciente)
        if control is None:
            print(f"El paciente {id_paciente} existe, pero no tiene controles registrados.")
            return

        datos_motor = control_a_datos_motor(control)

        try:
            resultado = calcular_score(datos_motor)
        except DatoInvalidoError as e:
            print(f"[ERROR] No se pudo calcular el score: {e}")
            return

        print(f"\nPaciente        : {id_paciente}")
        print(f"Fecha de control: {control['fecha_atencion']}")
        print(f"Establecimiento : {control['establecimiento']}")
        print(f"{'-' * 40}")
        print(f"Puntaje total   : {resultado.puntaje_total} / {PUNTAJE_MAXIMO_TEORICO}")
        print(f"Categoría       : {resultado.categoria.value}")
        print("Detalle:")
        for criterio, puntos in resultado.detalle.items():
            print(f"  + {puntos} pt(s)  <- {criterio}")

        print(f"{'-' * 40}")
        print("Recomendaciones:")
        for r in generar_recomendaciones(resultado):
            print(f"  [{r.prioridad.upper():8s}] {r.texto}")
    finally:
        con.close()


if __name__ == "__main__":
    print("Buscador de pacientes CDSS — escribe 'salir' para terminar.\n")
    try:
        while True:
            rut_ingresado = input(
                "Ingrese el RUT del paciente (sin puntos, con o sin guión): "
            ).strip()
            if rut_ingresado.lower() in ("salir", "exit", "q", ""):
                print("Fin.")
                break
            consultar_por_rut(rut_ingresado)
            print()  # línea en blanco antes de la siguiente consulta
    except KeyboardInterrupt:
        # Se presionó Ctrl+C: cerrar limpio en vez de mostrar un traceback.
        print("\nFin (interrumpido por el usuario).")
