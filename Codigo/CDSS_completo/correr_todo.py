"""
correr_todo.py — Ejecuta los pasos 5, 6 y 7 con UN solo clic (botón ▶ de VS Code)
================================================================================
  Paso 5: entrena el modelo           (entrenar_modelo.py)
  Paso 6: calcula el riesgo de toda la base y crea el Excel "..._con_riesgo.xlsx"   (motor_ecnt.py)
  Paso 7: corre las pruebas automáticas   (test_motor.py)

Debe estar en la MISMA carpeta que entrenar_modelo.py y motor_ecnt.py.
El Excel "prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx" lo busca solo, en esta carpeta
o hasta 3 carpetas más arriba.
"""
import sys
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
sys.path.insert(0, str(CARPETA))


def buscar_excel():
    for nivel in [CARPETA, *list(CARPETA.parents)[:3]]:
        for p in sorted(nivel.rglob("*riesgo TESIS*.xlsx")):
            if not p.name.startswith("~$") and "_con_riesgo" not in p.name:
                return p
    sys.exit("[ERROR] No encontré el Excel 'prueba de bd riesgo TESIS...'. Déjalo en la carpeta del proyecto.")


def raya(t):
    print("\n" + "#" * 78 + f"\n#  {t}\n" + "#" * 78)


excel = buscar_excel()
print(f"Usando la base: {excel}")

raya("PASO 5. ENTRENAR EL MODELO")
import entrenar_modelo
entrenar_modelo.main(str(excel))

raya("PASO 6. MOTOR: RIESGO DE TODA LA BASE")
import importlib
import motor_ecnt
importlib.reload(motor_ecnt)          # usa los JSON recién creados en el paso 5
motor_ecnt.main([str(excel)])

raya("PASO 7. PRUEBAS AUTOMÁTICAS")
try:
    import pytest
    resultado = pytest.main([str(CARPETA / "test_motor.py"), "-v", "-p", "no:cacheprovider"])
    print("\nTODAS LAS PRUEBAS OK" if resultado == 0 else "\nALGUNA PRUEBA FALLÓ: mándame una captura")
except ImportError:
    print("Falta pytest. Escribe en la terminal:  C:\\python\\python312\\python.exe -m pip install pytest")
    print("y vuelve a apretar ▶.")
