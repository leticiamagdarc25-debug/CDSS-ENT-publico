"""
rutas.py — Dónde están los archivos del programa y dónde se guardan los datos
============================================================================
· Ejecutando con Python (python app_cdss.py): todo está en esta misma carpeta.
· Instalado como programa (CDSS.exe, hecho con PyInstaller): los archivos del programa quedan en la carpeta de
  instalación (solo lectura) y la base de datos se guarda en la carpeta del usuario:
      %LOCALAPPDATA%\\CDSS_APS\\cdss_ecnt.db
  Así cada computador guarda sus propios datos y el instalador NUNCA lleva datos de pacientes.
"""
import os
import sys
from pathlib import Path

CONGELADO = getattr(sys, "frozen", False)                       # True cuando corre como CDSS.exe
CARPETA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if CONGELADO:
    DATOS = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "CDSS_APS"
    DATOS.mkdir(parents=True, exist_ok=True)
else:
    DATOS = CARPETA
