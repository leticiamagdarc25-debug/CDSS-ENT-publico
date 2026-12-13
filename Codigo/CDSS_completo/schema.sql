-- =============================================================================
-- schema.sql — Base de datos del CDSS ECNT (SQLite)
-- Proyecto de Titulación — Leticia Rivera C., Ing. Civil Biomédica, U. de Valparaíso
--
-- Diseño (de lo estable a lo que cambia):
--   establecimientos     catálogo de centros de salud (Paine y externos)
--   pacientes            1 fila por persona (datos que no cambian entre exámenes)
--   examenes_emp         1 fila por EMP (un paciente puede tener varios -> curva de tendencia)
--   diagnosticos_ecnt    ECNT registradas (desenlace del modelo)
--   modelos              versiones del modelo (archivo JSON que usa el motor)
--   evaluaciones_riesgo  resultado del motor para cada EMP y modelo (%, categoría, factores)
--   reglas_clinicas      Matriz de Reglas Clínicas (biomédicas y psicosociales)
--   recomendaciones      reglas que se activaron en cada evaluación
--   contexto_conversacion reglas "Considere al conversar" (X-01 a X-09)
--   plan_consensuado     plan acordado con la persona en la consulta (uno nuevo cada vez; no borra los anteriores)
--   plan_indicacion      decisión tomada con la persona en cada indicación del plan
--   cargas               registro de cada carga de datos (trazabilidad / integridad)
--
-- Privacidad: NO hay RUT ni nombres. El paciente se identifica con un ID anónimo.
-- Los rangos fisiológicos (CHECK) son los mismos que usa motor_ecnt.py (RANGOS).
-- =============================================================================
PRAGMA foreign_keys = ON;

-- -----------------------------------------------------------------------------
-- Catálogo de establecimientos. Los de Paine tienen "categoria_modelo" (la categoría que conoce el
-- modelo núcleo + social). Los externos la dejan NULL y se evalúan con el modelo "sin_territorio".
CREATE TABLE IF NOT EXISTS establecimientos (
    id_establecimiento TEXT PRIMARY KEY,                 -- código DEIS o código propio (ej. PAINE-MOYA)
    nombre             TEXT NOT NULL,
    comuna             TEXT NOT NULL,
    region             TEXT,
    tipo               TEXT CHECK (tipo IN ('CESFAM', 'CECOSF', 'Posta / PSR', 'Hospital', 'Otro')),
    ruralidad          TEXT CHECK (ruralidad IN ('Urbano', 'Rural', 'Mixto')),
    categoria_modelo   TEXT CHECK (categoria_modelo IN ('CESFAM R. Moya', 'CESFAM M. Á. Solar', 'Posta Huelquén',
                                   'PSR Pintué', 'Posta Chada', 'Posta Abrantes', 'PSR Rangue / otra')),
    es_cohorte_entrenamiento INTEGER NOT NULL DEFAULT 0 CHECK (es_cohorte_entrenamiento IN (0, 1)),
    responsable_datos  TEXT,
    fecha_registro     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pacientes (
    id_paciente        TEXT PRIMARY KEY,                 -- ID anónimo (ej. PAINE-000123)
    sexo               TEXT NOT NULL CHECK (sexo IN ('Hombre', 'Mujer', 'Intersexual', 'No informado', 'Desconocido')),
    nacionalidad       TEXT CHECK (nacionalidad IN ('Chilena', 'Extranjera')),
    pueblo_originario  TEXT CHECK (pueblo_originario IN ('SI', 'NO')),
    id_carga           INTEGER REFERENCES cargas(id_carga)
);

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS examenes_emp (
    id_examen          INTEGER PRIMARY KEY AUTOINCREMENT,
    id_paciente        TEXT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
    fecha_emp          DATE,                             -- AAAA-MM-DD
    edad_emp           INTEGER CHECK (edad_emp BETWEEN 0 AND 120),   -- el modelo solo calcula 15–64
    -- Mediciones clínicas (NULL = no medido o valor imposible eliminado en la limpieza)
    pas                REAL CHECK (pas BETWEEN 60 AND 260),          -- mmHg
    pad                REAL CHECK (pad BETWEEN 30 AND 160),          -- mmHg
    peso               REAL CHECK (peso BETWEEN 30 AND 250),         -- kg
    talla              REAL CHECK (talla BETWEEN 120 AND 220),       -- cm
    imc                REAL CHECK (imc BETWEEN 12 AND 70),           -- kg/m²
    cintura            REAL CHECK (cintura BETWEEN 45 AND 200),      -- cm
    glicemia           REAL CHECK (glicemia BETWEEN 40 AND 600),     -- mg/dL
    colesterol         REAL CHECK (colesterol BETWEEN 60 AND 500),   -- mg/dL
    audit              REAL CHECK (audit BETWEEN 0 AND 40),          -- puntos
    -- Hábitos y tamizajes del EMP
    fuma               TEXT CHECK (fuma IN ('SI', 'NO')),
    salud_mental       TEXT CHECK (salud_mental IN ('SI', 'NO', 'Sin dato')),
    tos                TEXT CHECK (tos IN ('SI', 'NO', 'Sin dato')),
    -- Determinantes sociales registrados en ese EMP (pueden cambiar entre exámenes)
    escolaridad        TEXT CHECK (escolaridad IN ('Básica incompleta o menos', 'Básica completa',
                                   'Media incompleta', 'Media o más', 'Sin dato')),
    ocupacion          TEXT CHECK (ocupacion IN ('Remunerado dependiente', 'Remunerado independiente',
                                   'Dueña de casa', 'Sin ocupación / cesante', 'Estudiante', 'Otra')),
    estado_civil       TEXT CHECK (estado_civil IN ('Soltero(a)', 'Casado(a) / conviviente',
                                   'Separado/divorciado/viudo', 'Desconocido')),
    prevision          TEXT CHECK (prevision IN ('Fonasa A', 'Fonasa B', 'Fonasa C', 'Fonasa D / Isapre / otra')),
    establecimiento    TEXT CHECK (establecimiento IN ('CESFAM R. Moya', 'CESFAM M. Á. Solar', 'Posta Huelquén',
                                   'PSR Pintué', 'Posta Chada', 'Posta Abrantes', 'PSR Rangue / otra')),
    sector             TEXT,
    id_establecimiento TEXT REFERENCES establecimientos(id_establecimiento),
    -- Trazabilidad
    origen             TEXT NOT NULL DEFAULT 'carga_excel'
                       CHECK (origen IN ('carga_excel', 'carga_establecimiento', 'ingreso_manual')),
    id_carga           INTEGER REFERENCES cargas(id_carga),
    UNIQUE (id_paciente, fecha_emp)
);
CREATE INDEX IF NOT EXISTS ix_examen_paciente ON examenes_emp(id_paciente, fecha_emp);
CREATE INDEX IF NOT EXISTS ix_examen_establecimiento ON examenes_emp(id_establecimiento);

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS diagnosticos_ecnt (
    id_diagnostico     INTEGER PRIMARY KEY AUTOINCREMENT,
    id_paciente        TEXT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
    ecnt               TEXT NOT NULL CHECK (ecnt IN ('HTA', 'DM', 'EPOC', 'ERC', 'Cardiopatía isquémica',
                                                    'Insuficiencia cardiaca', 'Enfermedad cerebrovascular')),
    codigo_cie10       TEXT,                             -- si se conoce
    fecha_registro     DATE,                             -- NULL en la base actual (no trae fechas)
    fuente             TEXT,
    UNIQUE (id_paciente, ecnt)
);

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS modelos (
    id_modelo          INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre             TEXT NOT NULL UNIQUE,             -- ej. nucleo_social
    archivo_json       TEXT NOT NULL,
    fecha_entrenamiento DATE,
    n_variables        INTEGER,
    auc_test           REAL,
    corte_moderado     REAL NOT NULL,                    -- probabilidad desde la que es Moderado
    corte_alto         REAL NOT NULL,                    -- probabilidad desde la que es Alto
    activo             INTEGER NOT NULL DEFAULT 0 CHECK (activo IN (0, 1)),
    parametros_json    TEXT NOT NULL                     -- copia completa del JSON (auditoría)
);
-- Solo un modelo activo a la vez
CREATE UNIQUE INDEX IF NOT EXISTS ux_un_modelo_activo ON modelos(activo) WHERE activo = 1;

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS evaluaciones_riesgo (
    id_evaluacion      INTEGER PRIMARY KEY AUTOINCREMENT,
    id_examen          INTEGER NOT NULL REFERENCES examenes_emp(id_examen) ON DELETE CASCADE,
    id_modelo          INTEGER NOT NULL REFERENCES modelos(id_modelo),
    fecha_calculo      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    calculable         INTEGER NOT NULL CHECK (calculable IN (0, 1)),
    motivo_no_calculable TEXT,
    logit              REAL,
    probabilidad       REAL CHECK (probabilidad BETWEEN 0 AND 1),
    categoria          TEXT NOT NULL CHECK (categoria IN ('Leve', 'Moderado', 'Alto', 'No calculable')),
    aportes_json       TEXT,                             -- aporte β·z de cada variable (explicación)
    prob_min           REAL,                             -- sexo Intersexual / No informado / Desconocido:
    prob_max           REAL,                             --   riesgo calculado como hombre y como mujer
    nota               TEXT,                             --   explicación del cálculo
    UNIQUE (id_examen, id_modelo)
);

-- -----------------------------------------------------------------------------
-- Matriz de Reglas Clínicas como DATOS (se edita sin tocar el código).
-- Ej.: dominio 'biomedico', variable 'pas', operador '>', umbral 130 -> recomendación.
--      dominio 'psicosocial', variable 'escolaridad', operador '=', valor_texto 'Básica incompleta o menos'.
--      dominio 'semaforo', variable 'categoria', operador '=', valor_texto 'Alto'.
-- Tipos de indicación (tabla de referencia: ver tipos_indicacion.csv)
CREATE TABLE IF NOT EXISTS tipos_indicacion (
    tipo               TEXT PRIMARY KEY,
    nombre             TEXT NOT NULL,
    que_incluye        TEXT,
    ejemplo            TEXT,
    responsable_sugerido TEXT,
    orden              INTEGER
);

CREATE TABLE IF NOT EXISTS reglas_clinicas (
    id_regla           TEXT PRIMARY KEY,                 -- ej. C-01
    dominio            TEXT NOT NULL CHECK (dominio IN ('alerta', 'semaforo', 'patologia', 'biomedico',
                                                       'demografico', 'psicosocial')),
    variable           TEXT NOT NULL,                    -- variable del EMP o derivada (cintura_riesgo, nivel_imc, dx_cv, categoria)
    operador           TEXT NOT NULL CHECK (operador IN ('>', '>=', '<', '<=', '=', 'entre', 'en')),
    umbral             REAL,
    umbral_max         REAL,                             -- solo para 'entre'
    valor_texto        TEXT,                             -- para '=' o 'en' (lista separada por |)
    excepto_si         TEXT,                             -- ej. dx_hta=SI (no aplicar si ya tiene HTA)
    solo_si            TEXT,                             -- ej. dx_dm=SI (aplicar solo si tiene DM) — matriz v5
    recomendacion      TEXT NOT NULL,                    -- mensaje clave (lo que explica el profesional)
    tipo               TEXT NOT NULL REFERENCES tipos_indicacion(tipo),
    prioridad          INTEGER DEFAULT 2 CHECK (prioridad IN (1, 2, 3)),   -- 1 = alerta / condición conocida
    pregunta_apertura  TEXT,                             -- matriz v4: pregunta para abrir la conversación (Averiguar)
    opcion_1           TEXT,                             -- la más simple
    opcion_2           TEXT,
    opcion_3           TEXT,                             -- la más exigente
    apoyo_familiar     TEXT,
    derivacion         TEXT,
    proximo_control    TEXT,
    fuente             TEXT,                             -- Guía EMP MINSAL 2013, documento de automanejo, etc.
    validada_por       TEXT,
    vigente            INTEGER NOT NULL DEFAULT 1 CHECK (vigente IN (0, 1))
);

-- Reglas "Considere al conversar" (contexto_conversacion.csv): ajustan la forma de conversar, no son indicaciones
CREATE TABLE IF NOT EXISTS contexto_conversacion (
    id_contexto        TEXT PRIMARY KEY,                 -- ej. X-01
    variable           TEXT NOT NULL,
    operador           TEXT NOT NULL CHECK (operador IN ('=', 'en')),
    valor_texto        TEXT NOT NULL,
    considere          TEXT NOT NULL,
    fuente             TEXT,
    reemplaza_a        TEXT,
    vigente            INTEGER NOT NULL DEFAULT 1 CHECK (vigente IN (0, 1))
);

-- Indicaciones entregadas en cada evaluación (ya resumidas por motor_reglas.py)
CREATE TABLE IF NOT EXISTS recomendaciones (
    id_evaluacion      INTEGER NOT NULL REFERENCES evaluaciones_riesgo(id_evaluacion) ON DELETE CASCADE,
    orden              INTEGER NOT NULL,
    indicacion         TEXT NOT NULL,
    tipo               TEXT REFERENCES tipos_indicacion(tipo),
    reglas             TEXT,                             -- reglas que la activaron (ej. C-01, C-02)
    motivo             TEXT,                             -- por qué (ej. pas 138 (> 130))
    PRIMARY KEY (id_evaluacion, orden)
);

-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cargas (
    id_carga           INTEGER PRIMARY KEY AUTOINCREMENT,
    archivo            TEXT NOT NULL,
    fecha_carga        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    filas_leidas       INTEGER,
    pacientes_cargados INTEGER,
    examenes_cargados  INTEGER,
    filas_rechazadas   INTEGER,
    valores_anulados   INTEGER,                          -- centinelas/aberrantes convertidos a NULL
    id_establecimiento TEXT REFERENCES establecimientos(id_establecimiento),
    detalle            TEXT
);

-- Errores de validación de cada carga (qué fila, qué campo, qué problema): se devuelven al establecimiento
CREATE TABLE IF NOT EXISTS errores_carga (
    id_carga           INTEGER NOT NULL REFERENCES cargas(id_carga) ON DELETE CASCADE,
    fila_excel         INTEGER,
    campo              TEXT,
    valor              TEXT,
    problema           TEXT,
    gravedad           TEXT CHECK (gravedad IN ('rechazo', 'advertencia'))
);

-- =============================================================================
-- VISTAS (consultas listas para el dashboard)
-- =============================================================================
-- Evaluación vigente de cada EMP = la más reciente (Paine: núcleo + social; externos: sin_territorio)
CREATE VIEW IF NOT EXISTS v_evaluacion_vigente AS
SELECT r.* FROM evaluaciones_riesgo r
WHERE r.id_evaluacion = (SELECT MAX(r2.id_evaluacion) FROM evaluaciones_riesgo r2 WHERE r2.id_examen = r.id_examen);

-- Último EMP de cada paciente con su riesgo
CREATE VIEW IF NOT EXISTS v_riesgo_actual AS
SELECT p.id_paciente, p.sexo, e.id_examen, e.fecha_emp, e.edad_emp, e.id_establecimiento, s.nombre AS establecimiento,
       s.comuna, e.pas, e.pad, e.imc, e.cintura, e.glicemia, m.nombre AS modelo,
       r.probabilidad, ROUND(100 * r.probabilidad, 1) AS riesgo_pct, r.categoria, r.motivo_no_calculable
FROM pacientes p
JOIN examenes_emp e ON e.id_paciente = p.id_paciente
LEFT JOIN establecimientos s ON s.id_establecimiento = e.id_establecimiento
JOIN v_evaluacion_vigente r ON r.id_examen = e.id_examen
JOIN modelos m ON m.id_modelo = r.id_modelo
WHERE e.fecha_emp = (SELECT MAX(e2.fecha_emp) FROM examenes_emp e2 WHERE e2.id_paciente = p.id_paciente);

-- Todos los EMP de cada paciente en orden (curva de tendencia)
CREATE VIEW IF NOT EXISTS v_tendencia AS
SELECT e.id_paciente, e.fecha_emp, e.edad_emp, e.pas, e.pad, e.imc, e.glicemia,
       ROUND(100 * r.probabilidad, 1) AS riesgo_pct, r.categoria
FROM examenes_emp e JOIN v_evaluacion_vigente r ON r.id_examen = e.id_examen
ORDER BY e.id_paciente, e.fecha_emp;

-- Semáforo por establecimiento y comuna (gestión / territorio / comparación entre centros)
CREATE VIEW IF NOT EXISTS v_semaforo_establecimiento AS
SELECT comuna, establecimiento, categoria, COUNT(*) AS pacientes, ROUND(AVG(riesgo_pct), 1) AS riesgo_medio_pct
FROM v_riesgo_actual GROUP BY comuna, establecimiento, categoria;

-- Registro de pacientes visualizados (cada ficha abierta en el buscador) y reportes impresos
CREATE TABLE IF NOT EXISTS visualizaciones (
    id_visualizacion   INTEGER PRIMARY KEY AUTOINCREMENT,
    id_paciente        TEXT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
    fecha_hora         TIMESTAMP NOT NULL,                 -- hora local del computador
    accion             TEXT NOT NULL CHECK (accion IN ('ficha', 'reporte'))
);
CREATE INDEX IF NOT EXISTS ix_visualizaciones_fecha ON visualizaciones(fecha_hora);

-- -----------------------------------------------------------------------------
-- PLAN ACORDADO CON LA PERSONA (matriz v4: Acordar, Ayudar y Acompañar de las 5 A)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS plan_consensuado (
    id_plan            INTEGER PRIMARY KEY AUTOINCREMENT,
    id_paciente        TEXT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
    id_examen          INTEGER REFERENCES examenes_emp(id_examen) ON DELETE SET NULL,   -- EMP en que se basó
    fecha_hora         TIMESTAMP NOT NULL,                 -- hora local del computador
    profesional        TEXT,
    disposicion        TEXT CHECK (disposicion IS NULL OR disposicion IN ('No lo ha pensado', 'Lo está pensando',
                                   'Está listo para empezar', 'Ya lo está haciendo')),
    barreras           TEXT,                               -- separadas por |  (ej. Económicas|Tiempo|Otra: …)
    meta               TEXT,                               -- en palabras de la persona
    confianza          INTEGER CHECK (confianza IS NULL OR confianza BETWEEN 0 AND 10),
    acompanante        TEXT,
    proximo_control    TEXT                                -- fecha AAAA-MM-DD
);
CREATE INDEX IF NOT EXISTS ix_plan_paciente ON plan_consensuado(id_paciente, fecha_hora);

CREATE TABLE IF NOT EXISTS plan_indicacion (
    id_plan            INTEGER NOT NULL REFERENCES plan_consensuado(id_plan) ON DELETE CASCADE,
    id_regla           TEXT NOT NULL,                      -- ej. C-01, C-02 (si se juntaron)
    decision           TEXT NOT NULL CHECK (decision IN ('Acordada', 'Adaptada', 'No por ahora', 'Derivación indicada')),
    opcion_elegida     INTEGER CHECK (opcion_elegida IS NULL OR opcion_elegida IN (1, 2, 3)),
    texto_adaptado     TEXT,                               -- si es Adaptada
    texto_acordado     TEXT,                               -- copia del texto acordado (queda aunque cambie el CSV)
    PRIMARY KEY (id_plan, id_regla)
);
