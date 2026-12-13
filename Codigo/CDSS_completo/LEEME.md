# CDSS de riesgo de ECNT — Atención Primaria (prueba de concepto)

Proyecto de Titulación — Leticia Rivera C., Ingeniería Civil Biomédica, Universidad de Valparaíso.

## Cómo usarlo (lo único que necesitas para la aplicación)

1. Abre esta carpeta en VS Code.
2. En la terminal (la línea debe terminar en esta carpeta), instala lo necesario una sola vez:
   ```
   C:\python\python312\python.exe -m pip install pandas numpy scikit-learn openpyxl pytest
   ```
3. Abre la aplicación:
   ```
   C:\python\python312\python.exe app_cdss.py
   ```
   Se abre el navegador en http://localhost:8000. Para cerrarla: Ctrl + C en la terminal.
4. Pestañas: **Cargar base de datos** → **Buscar paciente** (ficha, curva de evolución, reporte imprimible) → **Dashboard estadístico** (filtros por fecha y nivel de riesgo, gráfico de torta y de barras) → **Auditoría** (pacientes vistos en un día, en PDF) → Tipos de indicación → Matriz de reglas.

## Qué hace cada archivo

| Archivo | Para qué sirve |
|---|---|
| `app_cdss.py` | Abre la aplicación web local (servidor en tu computador) |
| `interfaz_cdss.html` | La página: cargar base de datos, buscar paciente (curva y reporte), dashboard estadístico, auditoría (PDF), tipos de indicación y matriz |
| `importar_emp.py` | Lee el Excel del EMP, calcula riesgo e indicaciones de cada EMP, búsqueda, exportación |
| `motor_ecnt.py` | El motor de riesgo: z-score → logit → sigmoide → semáforo (fórmula a mano) |
| `motor_reglas.py` | Aplica la Matriz de Reglas Clínicas y elige las indicaciones (máx. 6) |
| `servicio_cdss.py` | Une motor + reglas + base de datos |
| `reglas_clinicas.csv` | Matriz de indicaciones v5: 26 reglas actualizadas con la Circular B23 N°11 MINSAL 2023 (PSCV/HEARTS), el Marco operativo ECICEP 2021 y las Guías Alimentarias 2023 (sin validación clínica formal); se edita en Excel |
| `contexto_conversacion.csv` | 9 reglas "Considere al conversar" (X-01 a X-09) |
| `tipos_indicacion.csv` | Los 8 tipos de indicación |
| `schema.sql` | Estructura de la base de datos SQLite (`cdss_ecnt.db`, se crea sola) |
| `modelo_ecnt_*.json` | Los modelos entrenados (β, μ, σ, cortes del semáforo) |
| `entrenar_modelo.py` | Entrena los modelos con la base del estudio y guarda los JSON |
| `correr_todo.py` | Entrena + calcula la base del estudio + corre las pruebas (botón ▶) |
| `cargar_bd.py` | Crea la base con la base del estudio ("prueba de bd riesgo TESIS…") |
| `cargar_establecimiento.py` + `plantilla_carga_EMP.xlsx` | Carga datos de otros establecimientos y validación externa |
| `test_motor.py`, `test_reglas.py` | 29 pruebas automáticas: `C:\python\python312\python.exe -m pytest -v` |

## Privacidad

No subir a GitHub: `cdss_ecnt.db`, ningún `.xlsx` con pacientes, ni los Excel de resultados. Ver `.gitignore`.

## Crear el instalador para Windows (para entregar el programa sin Python)
1. Instalar una vez **Inno Setup 6** (gratis): https://jrsoftware.org/isdl.php
2. Doble clic en `instalador\construir_instalador.bat` (necesita internet la primera vez; tarda unos minutos).
3. Resultado: `instalador\salida\CDSS_APS_Instalador.exe`. Ese archivo se entrega; no lleva datos de pacientes.
4. El programa instalado guarda su base en `%LOCALAPPDATA%\CDSS_APS\cdss_ecnt.db` (ver `rutas.py`).
