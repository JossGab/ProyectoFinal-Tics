-- ============================================================================
-- Esquema SQLite equivalente para ejecución local inmediata sin servidor MySQL
-- Mantiene exactamente las mismas 6 tablas, restricciones y cardinalidad 1:N.
-- ============================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre_completo TEXT NOT NULL,
    correo TEXT NOT NULL UNIQUE,
    contrasena_hash TEXT NOT NULL,
    rol TEXT NOT NULL DEFAULT 'RECEPCION' CHECK (rol IN ('ADMIN', 'RECEPCION')),
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1)),
    fecha_creacion TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS socios (
    id_socio INTEGER PRIMARY KEY AUTOINCREMENT,
    dni TEXT NOT NULL UNIQUE CHECK (length(dni) = 8 AND dni GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'),
    nombres TEXT NOT NULL,
    apellidos TEXT NOT NULL,
    telefono TEXT NULL,
    correo TEXT NULL,
    fecha_registro TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'ACTIVO' CHECK (estado IN ('ACTIVO', 'INACTIVO'))
);

CREATE TABLE IF NOT EXISTS planes_membresia (
    id_plan INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre_plan TEXT NOT NULL,
    duracion_dias INTEGER NOT NULL CHECK (duracion_dias > 0),
    precio REAL NOT NULL CHECK (precio >= 0),
    descripcion TEXT NULL,
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1))
);

CREATE TABLE IF NOT EXISTS suscripciones (
    id_suscripcion INTEGER PRIMARY KEY AUTOINCREMENT,
    id_socio INTEGER NOT NULL,
    id_plan INTEGER NOT NULL,
    fecha_inicio TEXT NOT NULL,
    fecha_fin TEXT NOT NULL,
    estado_vigencia TEXT NOT NULL DEFAULT 'VIGENTE' CHECK (estado_vigencia IN ('VIGENTE', 'VENCIDA', 'CONGELADA')),
    fecha_congelacion TEXT NULL,
    FOREIGN KEY (id_socio) REFERENCES socios(id_socio) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (id_plan) REFERENCES planes_membresia(id_plan) ON UPDATE CASCADE ON DELETE RESTRICT,
    CHECK (fecha_fin >= fecha_inicio)
);

CREATE TABLE IF NOT EXISTS pagos (
    id_pago INTEGER PRIMARY KEY AUTOINCREMENT,
    id_suscripcion INTEGER NOT NULL,
    id_usuario INTEGER NULL,
    monto REAL NOT NULL CHECK (monto > 0),
    metodo_pago TEXT NOT NULL CHECK (metodo_pago IN ('EFECTIVO', 'YAPE', 'PLIN', 'TARJETA')),
    numero_operacion TEXT NULL,
    fecha_pago TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_suscripcion) REFERENCES suscripciones(id_suscripcion) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS asistencias (
    id_asistencia INTEGER PRIMARY KEY AUTOINCREMENT,
    id_socio INTEGER NOT NULL,
    id_suscripcion INTEGER NULL,
    id_usuario INTEGER NULL,
    fecha_hora_ingreso TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    acceso_permitido INTEGER NOT NULL CHECK (acceso_permitido IN (0, 1)),
    observacion TEXT NULL,
    FOREIGN KEY (id_socio) REFERENCES socios(id_socio) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (id_suscripcion) REFERENCES suscripciones(id_suscripcion) ON UPDATE CASCADE ON DELETE SET NULL,
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_suscripciones_socio_vigencia
    ON suscripciones (id_socio, estado_vigencia, fecha_fin);

CREATE INDEX IF NOT EXISTS idx_pagos_fecha_metodo
    ON pagos (fecha_pago, metodo_pago);

CREATE INDEX IF NOT EXISTS idx_asistencias_fecha_acceso
    ON asistencias (fecha_hora_ingreso, acceso_permitido);
