@echo off
REM ================================================================
REM  construir_instalador.bat  -  crea el instalador CDSS_APS_Instalador.exe
REM  Uso: doble clic. Necesita internet (la primera vez) y Python 3.11 a 3.13.
REM ================================================================
setlocal
cd /d "%~dp0.."
if not exist "app_cdss.py" goto ubicacion

REM ---- Buscar Python (3.11, 3.12 o 3.13) ----
set "PYCMD="
if exist "C:\python\python312\python.exe" set PYCMD="C:\python\python312\python.exe"
for %%V in (312 313 311) do (
  if not defined PYCMD if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set PYCMD="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
  if not defined PYCMD if exist "%ProgramFiles%\Python%%V\python.exe" set PYCMD="%ProgramFiles%\Python%%V\python.exe"
)
if not defined PYCMD (
  py -3 --version >nul 2>nul && set "PYCMD=py -3"
)
if not defined PYCMD goto sinpython
echo Python encontrado:
%PYCMD% --version

echo.
echo [1/4] Revisando que el programa funcione (pruebas automaticas)...
%PYCMD% -m pip install --quiet --upgrade pip pyinstaller pandas numpy openpyxl pytest
if errorlevel 1 goto error
%PYCMD% -m pytest -q
if errorlevel 1 goto error

echo.
echo [2/4] Creando CDSS.exe (tarda 1 a 3 minutos)...
%PYCMD% -m PyInstaller --noconfirm --clean --distpath instalador\dist --workpath instalador\build instalador\cdss.spec
if errorlevel 1 goto error

echo.
echo Creando la version portable (carpeta para extraer y usar, sin instalar)...
copy /y instalador\LEEME_USUARIO.txt instalador\dist\CDSS\ >nul
copy /y plantilla_carga_EMP.xlsx instalador\dist\CDSS\ >nul
if not exist instalador\salida mkdir instalador\salida
powershell -NoProfile -Command "Compress-Archive -Path 'instalador\dist\CDSS' -DestinationPath 'instalador\salida\CDSS_APS_portable.zip' -Force"
if errorlevel 1 goto error
echo Version portable lista: instalador\salida\CDSS_APS_portable.zip

echo.
echo [3/4] Buscando Inno Setup (version 6 o 7)...
set "ISCC="
for %%D in ("%ProgramFiles(x86)%\Inno Setup 7" "%ProgramFiles%\Inno Setup 7" "%LOCALAPPDATA%\Programs\Inno Setup 7" "%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6" "%LOCALAPPDATA%\Programs\Inno Setup 6") do (
  if not defined ISCC if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
)
if not defined ISCC goto sininno
echo Inno Setup encontrado: %ISCC%

echo.
echo [4/4] Creando el instalador...
"%ISCC%" instalador\cdss_setup.iss
if errorlevel 1 goto error
echo.
echo ================================================================
echo  LISTO. En instalador\salida quedaron dos opciones (ninguna lleva datos de pacientes):
echo   - CDSS_APS_portable.zip   : se extrae y se abre CDSS.exe (sin instalar)
echo   - CDSS_APS_Instalador.exe : instalador con accesos directos
echo ================================================================
explorer instalador\salida
pause
exit /b 0

:sininno
echo.
echo No encontre Inno Setup, asi que no se creo el instalador .exe.
echo Pero la VERSION PORTABLE si esta lista: instalador\salida\CDSS_APS_portable.zip
echo (se extrae en el otro computador y se abre CDSS.exe; no necesita Python).
explorer instalador\salida
pause
exit /b 0

:ubicacion
echo.
echo Este archivo debe estar DENTRO de la carpeta "instalador" del software
echo (por ejemplo CDSS_completo\instalador\construir_instalador.bat).
echo Muevalo a esa carpeta y vuelva a hacer doble clic.
pause
exit /b 1

:sinpython
echo.
echo No encontre Python en este computador.
echo Instale Python 3.12 desde https://www.python.org/downloads/
echo IMPORTANTE: en la primera pantalla marque la casilla "Add python.exe to PATH".
echo Luego vuelva a hacer doble clic en este archivo.
pause
exit /b 1

:error
echo.
echo Hubo un error. Copie el mensaje de arriba y envieselo a Claude.
pause
exit /b 1
