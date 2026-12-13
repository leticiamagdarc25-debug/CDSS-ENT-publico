# CDSS ECNT · Sistema de apoyo a la decisión clínica para estimar el riesgo de enfermedades crónicas no transmisibles en atención primaria

Prueba de concepto desarrollada como Proyecto de Ingeniería Biomédica (CBM621), Escuela de Ingeniería Civil Biomédica, Universidad de Valparaíso, 2026.

**Autora:** Leticia Rivera Celis · **Profesor guía:** César Galindo · **Co-guía:** Dr. Rodrigo Jiménez (CESFAM) · **Profesor corrector:** Hermes Mora

> **Privacidad.** Este repositorio contiene solo código, parámetros del modelo y documentación. No incluye la base de datos del EMP, la base local `cdss_ecnt.db` ni planillas con datos de pacientes. Para usar el sistema, cada establecimiento carga su propia base en el computador donde se instala.

> El riesgo que entrega el sistema es una estimación estadística y las indicaciones son una propuesta en validación clínica: no reemplazan el juicio profesional.
>
>  **Código:** la versión final del software está en la carpeta [`Codigo/CDSS_completo`](Codigo/CDSS_completo). Las figuras de esta guía están en `docs/img`.

## Contenido

- [1. Descripción general](#1-descripción-general)
- [2. Planificación y bitácora](#2-planificación-y-bitácora)
- [3. Arquitectura y estructura del código](#3-arquitectura-y-estructura-del-código)
- [4. Instalación y configuración](#4-instalación-y-configuración)
- [5. Etapa 1: datos](#5-etapa-1-datos)
- [6. Etapa 2: motor de cálculo](#6-etapa-2-motor-de-cálculo)
- [7. Etapa 3: matriz de reglas y plan consensuado](#7-etapa-3-matriz-de-reglas-y-plan-consensuado)
- [8. Etapa 4: aplicación](#8-etapa-4-aplicación)
- [9. Etapa 5: verificación y validación](#9-etapa-5-verificación-y-validación)
- [10. Continuidad del proyecto](#10-continuidad-del-proyecto)
- [Anexos](#anexos)
- [Referencias](#referencias)

Esta guía describe en detalle cómo se construyó el sistema, cómo instalarlo y usarlo, cómo reproducir el entrenamiento del modelo y cómo continuar su desarrollo. Está pensada para un profesional de la salud que quiera usar el software y para un desarrollador que quiera mantenerlo o ampliarlo.

## 1. Descripción general

El **CDSS ECNT** es una aplicación de escritorio para la atención primaria que carga la base del Examen de Medicina Preventiva (EMP), estima para cada examen el riesgo de presentar al menos una ECNT, explica qué variables elevan ese riesgo, propone indicaciones preventivas no farmacológicas y permite registrar un plan acordado con la persona. Incluye además un panel poblacional para el establecimiento. Funciona en un solo computador, sin internet, y los datos quedan en una base local.

### 1.1 Objetivo general

Desarrollar una prueba de concepto de un sistema de apoyo a la decisión clínica, con un motor de cálculo basado en un algoritmo de regresión logística, para estimar de forma automatizada y trazable el score de riesgo de presentar ECNT (hipertensión arterial, diabetes mellitus, EPOC, enfermedad renal crónica, cardiopatía isquémica, insuficiencia cardiaca y enfermedad cerebrovascular) en usuarios de 15 a 64 años con EMP, alcanzando un AUC superior al del score de Paine original.

### 1.2 Objetivos específicos desarrollados


**Tabla 1.** *Objetivos específicos, qué se desarrolló y estado de cumplimiento.*

| Objetivo | Qué se desarrolló | Indicadores y estado |
|---|---|---|
| OE1. Reformular el modelo de Paine con Elastic Net (riesgo 0–100 %), con AUC en prueba superior al del score original. | Modelo de 13 variables clínicas y sociales entrenado con 9.766 usuarios; parámetros en `modelo_ecnt_nucleo_social.json`. | AUC 0,817 vs 0,758; calibración 15,4 % vs 15,5 %; niveles 3,9 / 19,0 / 46,7 %. Cumplido. |
| OE2. Integrar motor, matriz de reglas y panel web con base local en una prueba de concepto funcional. | Aplicación web local con SQLite, matriz v5 (27 + 9 reglas), plan consensuado, panel, auditoría, informe e instalador. | Concordancia motor–modelo ≈ 0; 35/35 pruebas; 42 requerimientos verificados; carga en ≈ 25 s. Cumplido. |
| OE3. Evaluar con casos simulados y escala SUS en profesionales de APS. | Prueba de usuario y 10 casos (co-guía); formulario con 3 casos y SUS (6 médicos). | SUS 88,3; acuerdo 79,6 % sin desacuerdos; 17/18 funciones operativas. Cumplido, con el acuerdo en el límite de la meta (80 %). |

## 2. Planificación y bitácora

El proyecto se organizó en cinco fases a lo largo de 20 semanas. El software se desarrolló de forma incremental: cada versión se mostró al profesor guía y al co-guía, y sus observaciones quedaron registradas en una bitácora de decisiones que orientó la versión siguiente.


**Tabla 2.** *Planificación por fases y estado final.*

| Fase | Semanas | Resultado esperado | Estado |
|---|---|---|---|
| Inmersión | S1–S3 | Problema, datos y requisitos definidos | Cumplido |
| Diseño lógico y arquitectura | S4–S7 | Hito 1: diseño lógico finalizado | Cumplido con ajustes (cambio de método) |
| Desarrollo de software | S8–S13 | Hito 2: prueba de concepto funcionando | Cumplido |
| Pruebas y validación | S14–S16 | Verificación, casos simulados y SUS | Cumplido (9 al 11 de diciembre) |
| Cierre | S17–S20 | Informe final y examen de grado | En curso |

La Tabla 3 resume las decisiones más importantes registradas en la bitácora.


**Tabla 3.** *Bitácora de decisiones principales (2026).*

| Fecha | Decisión o hito | Motivo |
|---|---|---|
| 30-09 | Primera presentación del avance | Observación: el método stepwise del modelo original es cuestionable |
| 07-10 | Máximo tres objetivos específicos; reemplazar stepwise por regresión penalizada | Acuerdo con profesor guía y corrector |
| 09-10 | El co-guía autoriza reformular el modelo con Elastic Net | Respaldo clínico del autor del score original |
| 14-10 | Comparación de seis métodos; se elige Elastic Net | Desempeño equivalente con coeficientes interpretables |
| 22-10 | Motor v1: calcula el riesgo de un paciente o de toda la base | Sin balanceo de clases, para conservar la calibración |
| 23-10 | Modelo núcleo + social (13 variables) | Mantener los determinantes sociales, sello del modelo de Paine |
| 25-10 | Primera matriz de reglas y modelo sin territorio | Indicaciones automáticas y uso en otros centros |
| 01-11 a 03-11 | Carga de la base histórica, ficha con curva, panel, auditoría, sexo con cinco categorías | Pedidos del profesor guía tras la demostración |
| 02-11 | Redacción final de los objetivos | Observaciones del profesor corrector |
| 06-11 | ECICEP queda como trabajo futuro; se prioriza el plan consensuado | Tiempo disponible y límites de los datos |
| 07-11 | Matriz v4 desde normativa MINSAL y plan acordado con la persona | Indicaciones no aisladas, según el contexto de la persona |
| 12-11 | Segunda presentación del avance | Pedido: más detalle del motor, diagrama de arquitectura y figuras |
| 18-11 | Matriz v5 (Circular B23 N°11 de 2023, ECICEP, Guías Alimentarias) | Actualizar las fuentes normativas |
| 26-11 | Verificación funcional: 42 requerimientos y 35 pruebas automáticas | Cierre del OE2 |
| 27-11 | El co-guía aprueba el software; se agrega el ejercicio isométrico | Revisión clínica |
| 01-12 | Instalador para Windows; reunión con el profesor corrector sobre el método | Entrega del software al CESFAM |
| 09-12 a 11-12 | Evaluación con seis médicos (SUS) y validación del co-guía | Cierre del OE3 |

## 3. Arquitectura y estructura del código

El sistema tiene cuatro capas (Fig. 1): los datos (Excel del EMP y base SQLite), el motor de cálculo del riesgo, el motor de reglas y la interfaz web. Un servidor Python local atiende solo al propio computador (127.0.0.1, puerto 8000) y la interfaz se abre en el navegador.


<p align="center"><img src="docs/img/image4.png" width="559"><br><em>Figura 1. Arquitectura de la prueba de concepto: datos, cálculo, reglas e interfaz.</em></p>


**Tabla 4.** *Archivos principales del proyecto.*

| Archivo | Función |
|---|---|
| `app_cdss.py` | Servidor local; abre la interfaz en el navegador y atiende sus solicitudes |
| `servicio_cdss.py` | Lógica de la aplicación: carga, búsqueda, ficha, plan, panel y auditoría |
| `motor_ecnt.py` | Motor de riesgo: lee el JSON del modelo, prepara las variables y calcula el riesgo |
| `motor_reglas.py` | Motor de reglas: variables derivadas, activación de reglas y tarjetas de indicación |
| `importar_emp.py`, `cargar_bd.py` | Lectura y validación del Excel del EMP y carga en SQLite |
| `cargar_establecimiento.py` | Carga con plantilla estándar para otros centros y validación externa por terminal |
| `entrenar_modelo.py` | Entrenamiento y evaluación de los modelos; genera los JSON y la planilla de resultados |
| `correr_todo.py` | Ejecuta en un paso el entrenamiento, el cálculo de la base y las pruebas |
| `schema.sql` | Estructura de la base de datos |
| `interfaz_cdss.html` | Interfaz web (seis pestañas) |
| `reglas_clinicas.csv`, `contexto_conversacion.csv`, `tipos_indicacion.csv` | Matriz de reglas como datos editables |
| `modelo_ecnt_*.json` | Parámetros de los modelos entrenados |
| `test_motor.py`, `test_reglas.py` | Pruebas automáticas (pytest) |
| `rutas.py` | Ubicación de archivos y de la base, tanto en desarrollo como instalado |
| `instalador/` | `cdss.spec` (PyInstaller), `cdss_setup.iss` (Inno Setup), `construir_instalador.bat` y scripts de instalación |

## 4. Instalación y configuración

### 4.1 Usuario final

Requisitos: computador con Windows 10 u 11 de 64 bits y un navegador actualizado. No se necesita Python ni internet.

1. Ejecutar `CDSS_APS_Instalador.exe`. No requiere permisos de administrador: instala el programa en la carpeta del usuario y crea accesos directos en el menú Inicio y en el escritorio. Si Windows muestra el aviso «Windows protegió su PC», elegir «Más información» y «Ejecutar de todas formas» (el programa no tiene firma digital).
2. Como alternativa sin instalar, extraer `CDSS_APS_portable.zip` y abrir `CDSS.exe`.
3. Al abrir el programa se inicia el servidor local y el navegador muestra la aplicación.
4. En «Cargar base de datos», elegir el Excel del EMP y la opción «Empezar de cero» la primera vez, o «Sumar a lo que ya está» para agregar exámenes nuevos.

La base de datos queda en `%LOCALAPPDATA%\CDSS_APS` y no se borra al desinstalar. El instalador no contiene datos de pacientes.

### 4.2 Desarrollo y reproducción

Requisitos: Python 3.11 a 3.13 con pandas, NumPy, scikit-learn, openpyxl y pytest. Desde la carpeta del proyecto:

```
python -m pip install pandas numpy scikit-learn openpyxl pytest
python app_cdss.py                      # abre la aplicación en http://127.0.0.1:8000
python -m pytest -q                     # ejecuta las pruebas automáticas
python correr_todo.py                   # entrena, calcula la base y corre las pruebas
```


### 4.3 Construir el instalador

Hacer doble clic en `instalador\construir_instalador.bat`. El script busca Python, instala PyInstaller y las dependencias, corre las pruebas, genera `CDSS.exe` y una versión portable comprimida, y, si encuentra Inno Setup 6 o 7, compila `CDSS_APS_Instalador.exe`. Los archivos resultantes quedan en `instalador\salida`.

## 5. Etapa 1: datos

Se usó la base anonimizada del estudio de Paine: 16.681 usuarios de 15 a 64 años con un EMP por persona entre 2010 y 2021. El software también puede cargar la base histórica completa del EMP (26.407 exámenes de 17.757 personas), lo que permite seguir la evolución de quienes tienen más de un examen. Los registros se identifican con un código anónimo; no se usan RUT ni nombres.

Los valores fuera de rango fisiológico se tratan como faltantes. Los rangos aceptados son: edad 15–64 años, PAS 60–260 mmHg, PAD 30–160 mmHg, IMC 12–70 kg/m², cintura 45–200 cm, glicemia 40–600 mg/dL, colesterol 60–500 mg/dL y AUDIT 0–40 puntos. Para el modelo se excluyeron 5 registros sin sexo y 2.724 con alguna de las 13 variables faltante, y quedaron 13.952 casos completos (prevalencia de ECNT de 15,8 %).


<p align="center"><img src="docs/img/image3.png" width="338"><br><em>Figura 2. Flujo de preprocesamiento de la base de datos del EMP de Paine.</em></p>

## 6. Etapa 2: motor de cálculo

El motor transforma los datos de un EMP en un riesgo de 0 a 100 % en cinco pasos (Fig. 3). El modelo se entrena una sola vez; el software solo lee sus parámetros y aplica la fórmula.


<p align="center"><img src="docs/img/m1_pasos.png" width="720"><br><em>Figura 3. Pasos del motor de cálculo.</em></p>

### 6.1 Partición y validación cruzada

Las personas se dividieron en 70 % para entrenamiento (9.766) y 30 % para prueba (4.186), de forma estratificada y con semilla 2026. Dentro del entrenamiento, una validación cruzada de cinco pliegues eligió los hiperparámetros (Fig. 4). El conjunto de prueba se usó una sola vez, al final.


<p align="center"><img src="docs/img/m4_particion.png" width="702"><br><em>Figura 4. División de las personas y validación cruzada dentro del entrenamiento.</em></p>

### 6.2 Regresión logística con Elastic Net

Las variables numéricas se estandarizan como z = (valor − media) / desviación estándar, con los parámetros del entrenamiento, y las categóricas se codifican como 0/1 frente a una categoría de referencia. El logit es la suma del intercepto y del aporte de cada variable, y la función logística lo convierte en probabilidad (Fig. 5).


<p align="center"><img src="docs/img/m2_sigmoide.png" width="598"><br><em>Figura 5. Curva logística del motor con los niveles de riesgo.</em></p>

Elastic Net agrega a la estimación una penalización que combina L1 y L2 (Fig. 6). Se probaron 12 valores de C entre 0,001 y 10 y mezclas L1 de 0,2; 0,5 y 0,8. La combinación elegida fue C = 0,152 (λ = 6,58) con mezcla 0,5. La parte L1 llevó a cero la nacionalidad, Fonasa A, estudiante, otra ocupación, PSR Rangue y Posta Chada; la parte L2 repartió el peso entre variables sociales correlacionadas (Fig. 7).


<p align="center"><img src="docs/img/m5_penalizacion.png" width="676"><br><em>Figura 6. Penalizaciones L1, L2 y Elastic Net.</em></p>


<p align="center"><img src="docs/img/m6_coeficientes.png" width="559"><br><em>Figura 7. Coeficientes del modelo núcleo + social.</em></p>

### 6.3 Archivo del modelo

El modelo completo queda en un archivo JSON con su fecha, los tamaños de entrenamiento y prueba, los hiperparámetros, las métricas, el intercepto, los cortes de riesgo, la media, la desviación y el coeficiente de cada variable numérica, y los coeficientes de cada categoría. Extracto:

```
{ "modelo": "Elastic Net ECNT Paine — nucleo_social",
  "hiperparametros": { "C": 0.152, "lambda": 6.579, "l1_ratio": 0.5, "balanceo": false, "semilla": 2026 },
  "intercepto": -2.5755,
  "cortes_semaforo": { "moderado_desde": 0.1, "alto_desde": 0.3 },
  "numericas": { "edad": { "media": 38.748, "desv": 12.147, "beta": 0.6778 }, ... },
  "categoricas": { "sexo": { "referencia": "Hombre", "betas": { "Mujer": 0.3758 } }, ... } }
```


### 6.4 Ejemplo de cálculo

Para una mujer de 52 años con presión 140/88 mmHg, IMC 31 kg/m², cintura 98 cm, glicemia 110 mg/dL, escolaridad básica completa, dueña de casa, casada y Fonasa B, atendida en el CESFAM R. Moya, el logit es +0,005 y el riesgo 50,1 % (nivel Alto). La Fig. 8 muestra cómo se construye: la edad y la presión sistólica son los factores que más elevan el riesgo. El mismo cálculo realizado a mano en planilla coincide con el software.


<p align="center"><img src="docs/img/m3_cascada.png" width="650"><br><em>Figura 8. Aporte de cada variable al logit de la paciente del ejemplo.</em></p>

### 6.5 Casos especiales

- **Sexo distinto de hombre o mujer.** El modelo se entrenó con hombres y mujeres. Para Intersexual, No informado y Desconocido el riesgo se calcula en el punto medio (mitad del coeficiente de Mujer) y se informa el rango entre ambos.
- **Establecimientos fuera de Paine.** Deben evaluarse con el modelo sin territorio (12 variables, AUC 0,816), con el aviso de que el resultado está pendiente de validación externa.
- **Datos faltantes.** Si falta una variable del modelo, el examen se marca como «No calculable» y se indica qué dato completar.

## 7. Etapa 3: matriz de reglas y plan consensuado

Las reglas se guardan como datos en archivos CSV, de modo que un profesional puede modificar un texto o un umbral sin tocar el código. La matriz v5 se construyó desde la Circular B23 N°11 de 2023 (Programa de Salud Cardiovascular y protocolo HEARTS) [1], el Marco operativo ECICEP [2], las Guías Alimentarias para Chile [3] y, para lo que esos documentos no cubren, la Guía Clínica del EMP [4]. No tiene validación clínica formal.


**Tabla 5.** *Estructura de una regla de indicación (`reglas_clinicas.csv`).*

| Columna | Contenido |
|---|---|
| `id_regla`, `dominio` | Código (A-01, C-03…) y grupo: alerta, semáforo, patología, biomédico o demográfico |
| `variable`, `operador`, `umbral`, `umbral_max`, `valor_texto` | Condición que activa la regla (operadores >, ≥, <, ≤, =, entre, en) |
| `excepto_si`, `solo_si` | Condiciones que impiden o restringen la regla (por ejemplo, si ya tiene HTA) |
| `recomendacion` | Mensaje clave que explica el profesional |
| `tipo`, `prioridad` | Tipo de indicación y orden en que se muestra (1 = alertas y condiciones conocidas) |
| `pregunta_apertura` | Pregunta para iniciar la conversación |
| `opcion_1` a `opcion_3` | Opciones de menor a mayor exigencia |
| `apoyo_familiar`, `derivacion`, `proximo_control` | Rol de la familia, derivación y seguimiento |
| `fuente`, `validada_por`, `vigente` | Respaldo normativo, responsable y si la regla está activa |

Hay 27 reglas de indicación: 7 alertas de derivación (por ejemplo, presión ≥ 180/110 mmHg o glicemia ≥ 126 mg/dL sin diagnóstico), 3 según el nivel de riesgo, 6 para patologías conocidas, 10 por factores biomédicos y 1 demográfica. Las 9 reglas de contexto (`contexto_conversacion.csv`) no generan indicaciones: aparecen en el recuadro «Considere al conversar» según escolaridad, ocupación, previsión, nacionalidad o territorio. A pedido del co-guía, la regla de presión elevada incluye el ejercicio isométrico como opción [5].

En la ficha se muestran todas las alertas y hasta seis tarjetas de indicación. En cada tarjeta el profesional pregunta, explica y acuerda con la persona una de las opciones, una versión adaptada o «no por ahora». El plan se registra con cuatro campos (meta, acompañante, próximo control y profesional) y no se puede guardar si queda una indicación sin decidir. Cada plan se guarda con fecha sin borrar los anteriores.

## 8. Etapa 4: aplicación

La aplicación tiene seis pestañas. «Cargar base de datos» valida e importa el Excel y descarga los resultados. «Buscar paciente» abre la ficha por identificador, con autocompletado. «Dashboard estadístico» resume la población (cada persona se cuenta una vez, con su último EMP) con filtros por período, nivel de riesgo, sexo y edad, la distribución por establecimiento y los factores predominantes en el nivel Alto. «Auditoría» registra las fichas abiertas y los informes impresos de cada día. «Tipos de indicación» y «Matriz de reglas» muestran el contenido de las reglas.

La base SQLite tiene tablas para establecimientos, pacientes, exámenes, diagnósticos, versiones del modelo, evaluaciones de riesgo (con el aporte de cada variable), reglas, indicaciones, planes, cargas y errores de carga, y visualizaciones. Cada carga queda registrada con sus filas leídas, rechazadas y corregidas, lo que permite rastrear el origen de cada dato.


<p align="center"><img src="docs/img/image6.png" width="559"><br><em>Figura 9. Pestaña «Cargar base de datos».</em></p>


> **Figura 10.** *Tarjetas de indicación para conversar y acordar con la persona.* La captura se incluye en el informe escrito y no se publica aquí porque muestra el registro de una persona.


> **Figura 11.** *Registro del plan acordado.* La captura se incluye en el informe escrito y no se publica aquí porque muestra el registro de una persona.


<p align="center"><img src="docs/img/image10.png" width="546"><br><em>Figura 12. Panel estadístico poblacional.</em></p>


> **Figura 13.** *Informe imprimible para la persona.* La captura se incluye en el informe escrito y no se publica aquí porque muestra el registro de una persona.

## 9. Etapa 5: verificación y validación

### 9.1 Verificación

El riesgo calculado por el motor se comparó con el de scikit-learn en los 4.186 casos de prueba, con diferencia prácticamente nula. Se escribieron 35 pruebas automáticas con pytest para el motor y las reglas, todas aprobadas. Se recorrió una lista de 42 requerimientos funcionales y no funcionales con archivos de prueba de carga (carga inicial, suma de exámenes y errores intencionales) y un cálculo manual en planilla. La opción «Sumar» no duplica exámenes y la carga rechaza, informando el motivo, las filas sin identificador, fecha o edad válida.

### 9.2 Prueba de usuario del co-guía


**Tabla 6.** *Prueba de usuario: funcionamiento y utilidad en la consulta (1 = nada, 5 = mucho).*

| Función | ¿Funcionó? | Utilidad | Comentario |
|---|---|---|---|
| Buscar paciente | Sí | 5 | El ID debiera vincularse al registro clínico |
| Riesgo del paciente | Sí | 5 | Excelente información |
| Factores que mueven el riesgo | Sí | 5 |  |
| Curva de evolución | Sí | 5 | Permite evaluar la conducta |
| Alertas de derivación | Sí | 3 |  |
| Tarjetas de indicación | Sí | 4 | Agregar texto libre para otras opciones |
| Contexto social | Sí | 5 | Facilita la comprensión y el abordaje |
| Registrar el plan | Sí | 4 |  |
| Guardar el plan | Sí | 5 |  |
| Informe del paciente | Sí | 5 |  |
| Informe solo con lo acordado | Sí | 1 | Debieran quedar registrados también los rechazos |
| Firma y aviso | Sí | 5 |  |
| Panel: población por nivel | Sí | 3 |  |
| Panel: filtros | Sí | 5 | Permite evaluar el contexto de salud pública |
| Panel: establecimientos | Sí | 4 | Para acciones locales |
| Panel: grupo de riesgo Alto | Sí | 5 |  |
| Auditoría | Sí | 2 |  |
| Matriz de reglas | En parte | 3 | No facilita el proceso al usuario final |

### 9.3 Casos simulados del co-guía


**Tabla 7.** *Evaluación de los 10 casos simulados (escala 1–5).*

| Caso | Riesgo (nivel) | Coherencia | Indicaciones | ¿Usaría el plan? |
|---|---|---|---|---|
| 01 Mujer joven sin factores | 2,4 % (Leve) | 5 | 5 | Sí |
| 02 Hombre 50 años, valores límite | 17,8 % (Moderado) | 3 | 4 | Sí |
| 03 Hombre 58 años, varios factores | 76,6 % (Alto) | 5 | 5 | Sí |
| 04 Glicemia 162 sin diagnóstico | 36,7 % (Alto) | 5 | 5 | Sí |
| 05 Presión 165/102 sin diagnóstico | 35,5 % (Alto) | 3 | 3 | No |
| 06 Hipertensión diagnosticada | 60,2 % (Alto) | 5 | 5 | Sí |
| 07 Hombre 22 años, AUDIT 18 | 2,4 % (Leve) | 5 | 5 | Sí |
| 08 Determinantes sociales desfavorables | 50,2 % (Alto) | 5 | 4 | No |
| 09 Hombre 64 años | 45,5 % (Alto) | 4 | 1 | No |
| 10 Sin medición de cintura | No calculable | 1 | — | No |

Las observaciones fueron: en el caso 5, la indicación es muy general; en el caso 8, conviene priorizar tres o cuatro indicaciones; en el caso 9, con riesgo alto y varios parámetros alterados, no se mostraron indicaciones asociadas, lo que debe revisarse; y en el caso 10, aun sin riesgo calculable, el sistema debiera sugerir acciones según los parámetros alterados.

### 9.4 Formulario de evaluación y escala SUS

Seis médicos con experiencia en EMP respondieron el formulario anónimo el 9 de diciembre: uno con más de 10 años en APS, cuatro con 2 a 5 años y uno con menos de 2 años. Tres de ellos respondieron el ítem 3 («pensé que el sistema era fácil de usar») en sentido contrario al resto de sus respuestas; se consideró una lectura invertida y se corrigió.


**Tabla 8.** *Puntaje SUS por participante.*

| Participante | P1 | P2 | P3 | P4 | P5 | P6 | Media |
|---|---|---|---|---|---|---|---|
| SUS sin corrección | 90 | 100 | 72,5 | 55 | 82,5 | 100 | 83,3 |
| SUS con ítem 3 corregido | 100 | 100 | 82,5 | 55 | 92,5 | 100 | 88,3 |

En los tres casos del formulario se obtuvieron 54 respuestas: 43 «Sí» (79,6 %), 11 «Parcialmente» y ninguna «No». Por pregunta, el nivel de riesgo fue coherente en 14 de 18 respuestas, las indicaciones pertinentes en 14 de 18 y los médicos usarían la información en 15 de 18. Los seis asignaron nota 7 al sistema. Lo más útil, según sus comentarios, fue el desglose del peso de cada factor de riesgo, las recomendaciones para conversar con el usuario y la visualización de los datos del paciente.

## 10. Continuidad del proyecto

### 10.1 Mejoras pendientes

1. Revisar por qué el caso 9 no mostró indicaciones con parámetros alterados.
2. Ejecutar las reglas biomédicas aunque el riesgo sea «No calculable».
3. Registrar en el informe también las indicaciones rechazadas.
4. Reducir a tres o cuatro las tarjetas visibles o mejorar su priorización.
5. Hacer visible la opción de texto libre para indicaciones propias.
6. Verificar que los establecimientos externos se evalúen siempre con el modelo sin territorio.

### 10.2 Uso en otra comuna

El modelo no debe reentrenarse para usarse en otra comuna, como Las Cabras. El procedimiento recomendado es: (1) obtener una base anonimizada con los diagnósticos de ECNT y la autorización de la dirección y del comité de ética; (2) cargarla con la plantilla estándar y realizar la validación externa con `cargar_establecimiento.py`, que entrega el AUC, el riesgo predicho frente a la prevalencia, la pendiente y el ajuste sugerido del intercepto; (3) si los porcentajes resultan desplazados, recalibrar solo el intercepto en una copia del JSON. Se recomiendan al menos 100 personas con ECNT para la validación.

### 10.3 Trabajo futuro

- Validación externa en otras comunas y validación clínica formal de la matriz de reglas.
- Análisis estadísticos adicionales: diferencia pareada de AUC con el puntaje original, tabla de sensibilidad y especificidad por corte, imputación múltiple, cuantificación de la colinealidad e interacciones.
- Versión institucional con búsqueda por RUT, usuarios con clave, registro de accesos y base cifrada, conforme a la Ley 20.584 [6].
- Interoperabilidad con la ficha clínica electrónica mediante HL7 FHIR y un panel configurable por cada establecimiento.

## Anexos

### Anexo A. Coeficientes del modelo núcleo + social


**Tabla 9.** *Variables numéricas: media, desviación estándar y coeficiente.*

| Variable | Media | DE | β (por DE) | OR por unidad clínica |
|---|---|---|---|---|
| Edad (años) | 38,75 | 12,15 | 0,678 | 1,75 por 10 años |
| PAS (mmHg) | 117,36 | 14,77 | 0,379 | 1,29 por 10 mmHg |
| PAD (mmHg) | 71,44 | 11,41 | 0,273 | 1,27 por 10 mmHg |
| IMC (kg/m²) | 28,53 | 5,23 | 0,304 | 1,34 por 5 kg/m² |
| Cintura (cm) | 95,41 | 12,64 | 0,131 | 1,11 por 10 cm |
| Glicemia (mg/dL) | 105,51 | 29,56 | 0,234 | 1,08 por 10 mg/dL |


**Tabla 10.** *Variables categóricas: referencia y coeficientes (OR).*

| Variable | Referencia | Categoría: β (OR) |
|---|---|---|
| Sexo | Hombre | Mujer: 0,376 (1,46) |
| Escolaridad | Media o más | Básica incompleta o menos: 0,206 (1,23) · Media incompleta: 0,138 (1,15) · Básica completa: 0,117 (1,12) · Sin dato: −0,056 (0,95) |
| Ocupación | Remunerado dependiente | Dueña de casa: 0,102 (1,11) · Independiente: 0,068 (1,07) · Cesante: −0,066 (0,94) · Estudiante y otra: 0 |
| Estado civil | Soltero(a) | Casado(a)/conviviente: 0,012 (1,01) · Separado/divorciado/viudo: −0,156 (0,86) · Desconocido: −0,442 (0,64) |
| Previsión | Fonasa D/Isapre/otra | Fonasa B: 0,051 (1,05) · Fonasa C: 0,042 (1,04) · Fonasa A: 0 |
| Nacionalidad | Chilena | Extranjera: 0 |
| Establecimiento | CESFAM R. Moya | PSR Pintué: 0,423 (1,53) · Posta Abrantes: 0,402 (1,50) · CESFAM M. Á. Solar: 0,252 (1,29) · Posta Huelquén: −0,245 (0,78) · PSR Rangue/otra y Posta Chada: 0 |

Intercepto: −2,5755. Hiperparámetros: C = 0,152 (λ = 6,58), mezcla L1 = 0,5, sin balanceo, semilla 2026.

### Anexo B. Reproducir el entrenamiento

En Windows (PowerShell), desde la carpeta del software y con la base del estudio en la misma carpeta:

```
mkdir respaldo_modelos; Copy-Item modelo_ecnt_*.json respaldo_modelos\
$env:PYTHONUTF8=1
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
python entrenar_modelo.py "prueba de bd riesgo TESIS 18 OCTUBRE 2026.xlsx" | Tee-Object -FilePath resultados_validacion.txt
```


El script entrena los cuatro modelos, escribe los archivos JSON y genera `Resultados_motor/entrenamiento.xlsx`, con el resumen, la comparación de incluidos y excluidos, los coeficientes, la calibración por deciles, los niveles de riesgo, la no linealidad y los OR crudos y ajustados. Las cifras del informe escrito se reprodujeron con este procedimiento el 10 de noviembre de 2026.

### Anexo C. Instrumento de evaluación

Parte A (por caso): ¿el nivel de riesgo es coherente con el caso?; ¿las indicaciones son pertinentes para esta persona?; ¿usaría esta información para conversar con la persona? (Sí / Parcialmente o Tal vez / No). Parte B: escala SUS de 10 ítems, de 1 (totalmente en desacuerdo) a 5 (totalmente de acuerdo); los ítems impares aportan la respuesta menos 1 y los pares 5 menos la respuesta, y la suma se multiplica por 2,5 [7]. Parte C: comentarios abiertos y nota global de 1 a 7.

### Anexo D. Herramientas utilizadas

Python (pandas, NumPy, scikit-learn), SQLite, HTML y JavaScript, pytest, PyInstaller, Inno Setup, Microsoft Forms y GitHub para el control de versiones del código (sin datos de pacientes). Se utilizó Claude (IA generativa de Anthropic) como apoyo en programación, redacción y revisión; las decisiones metodológicas y los resultados fueron revisados por la autora y discutidos con la comisión.


## Referencias

1. Ministerio de Salud de Chile. Circular B23 N°11: Programa de Salud Cardiovascular, protocolo HEARTS y estrategia ECICEP. Santiago: MINSAL; 3 de julio de 2023.
2. Ministerio de Salud de Chile. Marco operativo: Estrategia de Cuidado Integral Centrado en las Personas para la promoción, prevención y manejo de la cronicidad en contexto de multimorbilidad (ECICEP). Santiago: MINSAL; 2021.
3. Ministerio de Salud de Chile. Guías Alimentarias para Chile. 3.ª ed. Santiago: MINSAL; 2023.
4. Ministerio de Salud de Chile. Guía Clínica: Examen de Medicina Preventiva. Santiago: MINSAL; 2013.
5. Edwards JJ, et al. Exercise training and resting blood pressure: a large-scale pairwise and network meta-analysis of randomised controlled trials. Br J Sports Med. 2023;57:1317–1326.
6. Chile. Ley 20.584: regula los derechos y deberes que tienen las personas en relación con acciones vinculadas a su atención en salud. Diario Oficial; 2012.
7. Brooke J. SUS: a "quick and dirty" usability scale. En: Jordan PW, Thomas B, Weerdmeester BA, McClelland IL, editores. Usability evaluation in industry. London: Taylor & Francis; 1996. p. 189–194.
