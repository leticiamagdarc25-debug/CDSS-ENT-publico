# -*- mode: python ; coding: utf-8 -*-
# cdss.spec — Receta de PyInstaller para crear CDSS.exe (no necesita Python instalado en el computador de destino).
# Se usa desde construir_instalador.bat. NO incluye datos de pacientes: la base se crea en %LOCALAPPDATA%\CDSS_APS.
from pathlib import Path

RAIZ = Path(SPECPATH).parent
ARCHIVOS = ["interfaz_cdss.html", "schema.sql", "reglas_clinicas.csv", "contexto_conversacion.csv",
            "tipos_indicacion.csv", "modelo_ecnt_nucleo.json", "modelo_ecnt_nucleo_social.json",
            "modelo_ecnt_sin_territorio.json", "modelo_ecnt_extendido.json", "plantilla_carga_EMP.xlsx"]

a = Analysis(
    [str(RAIZ / "app_cdss.py")],
    pathex=[str(RAIZ)],
    datas=[(str(RAIZ / f), ".") for f in ARCHIVOS],
    hiddenimports=["openpyxl", "openpyxl.cell._writer"],
    excludes=["sklearn", "scipy", "matplotlib", "tkinter", "pytest", "IPython", "notebook"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CDSS", console=True,
          icon=str(Path(SPECPATH) / "cdss.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="CDSS")
