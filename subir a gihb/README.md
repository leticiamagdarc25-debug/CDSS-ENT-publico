# CDSS-ENT-publico

**PoC de un CDSS (Sistema de Apoyo a la Decisión Clínica) para riesgo de enfermedades no transmisibles en Atención Primaria de Salud (APS).**

Proyecto de Titulación, Ingeniería Civil Biomédica, Universidad de Valparaíso.
Autora: Leticia Rivera C.
Profesores guías: Dr. César Galindo y Rodrigo Jiménez.

## Descripción

Prueba de concepto de una herramienta para el profesional de salud en el box de atención. A partir de los datos del paciente calcula un puntaje de riesgo y propone recomendaciones no farmacológicas (ejercicio, dieta DASH, derivación a nutricionista o programa Vida Sana).

El modelo se basa en la cohorte EMPAM de Paine (2010-2021).

## Componentes

| Componente | Descripción | Estado |
|---|---|---|
| Algoritmo (Python) | Puntaje aditivo de riesgo 0-24 (Leve 0-8, Moderado 9-16, Alto 17-24) | ✅ Operativo |
| Base de datos | SQLite con datos anonimizados (no incluida en este repositorio) | ✅ Operativa |
| Matriz de Reglas Clínicas | Selección de recomendaciones según puntaje y variables alteradas | 🔄 En validación con médico |
| Interfaz Usuaria / Dashboard Web | Búsqueda por RUT, datos del paciente, tendencia de riesgo y alertas | ⏳ Pendiente |
| Interoperabilidad | Modelado teórico HL7 FHIR (Guía de Implementación Core CL) | ⏳ Pendiente |

## Estructura del repositorio

- `motor_riesgo.py`: cálculo del puntaje de riesgo
- `matriz_recomendaciones.py`: recomendaciones no farmacológicas según el puntaje
- `buscar_paciente.py`: consulta de pacientes en la base de datos

## Tecnologías

Python · SQLite

## Alcance

- Uso exclusivo por profesionales de salud.
- Sin conexión en vivo a fichas clínicas electrónicas comerciales.
- Modelo de riesgo fijo (cohorte de Paine).

## Datos

Por seguridad, los datos de la cohorte **no** se publican en este repositorio.
