-- ============================================================================
-- Sistema de Control de Membresías y Asistencias para Gimnasios (MYPE Perú)
-- Script SQL para MySQL 8.0+ / MariaDB (MySQL Workbench / phpMyAdmin)
-- Incluye mejoras de integridad referencial, baja lógica y validaciones.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS gimnasio_tic
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE gimnasio_tic;

-- 1. Tabla: usuarios (Personal del gimnasio: ADMIN / RECEPCION)
CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario INT AUTO_INCREMENT PRIMARY KEY,
    nombre_completo VARCHAR(100) NOT NULL,
    correo VARCHAR(100) NOT NULL UNIQUE,
    contrasena_hash VARCHAR(255) NOT NULL,
    rol ENUM('ADMIN', 'RECEPCION') NOT NULL DEFAULT 'RECEPCION',
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    fecha_creacion DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. Tabla: socios (Clientes del gimnasio, clave de check-in: DNI 8 dígitos)
CREATE TABLE IF NOT EXISTS socios (
    id_socio INT AUTO_INCREMENT PRIMARY KEY,
    dni CHAR(8) NOT NULL UNIQUE,
    nombres VARCHAR(80) NOT NULL,
    apellidos VARCHAR(80) NOT NULL,
    telefono VARCHAR(15) NULL,
    correo VARCHAR(100) NULL,
    fecha_registro DATE NOT NULL,
    estado ENUM('ACTIVO', 'INACTIVO') NOT NULL DEFAULT 'ACTIVO',
    CONSTRAINT chk_socio_dni CHECK (dni REGEXP '^[0-9]{8}$')
) ENGINE=InnoDB;

-- 3. Tabla: planes_membresia (Catálogo de planes en Soles S/)
CREATE TABLE IF NOT EXISTS planes_membresia (
    id_plan INT AUTO_INCREMENT PRIMARY KEY,
    nombre_plan VARCHAR(60) NOT NULL,
    duracion_dias INT NOT NULL,
    precio DECIMAL(8, 2) NOT NULL,
    descripcion TEXT NULL,
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT chk_plan_duracion CHECK (duracion_dias > 0),
    CONSTRAINT chk_plan_precio CHECK (precio >= 0)
) ENGINE=InnoDB;

-- 4. Tabla: suscripciones (Contratos de membresía adquiridos por socios)
CREATE TABLE IF NOT EXISTS suscripciones (
    id_suscripcion INT AUTO_INCREMENT PRIMARY KEY,
    id_socio INT NOT NULL,
    id_plan INT NOT NULL,
    fecha_inicio DATE NOT NULL,
    fecha_fin DATE NOT NULL,
    estado_vigencia ENUM('VIGENTE', 'VENCIDA', 'CONGELADA') NOT NULL DEFAULT 'VIGENTE',
    fecha_congelacion DATE NULL,
    CONSTRAINT fk_suscripcion_socio
        FOREIGN KEY (id_socio) REFERENCES socios(id_socio)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_suscripcion_plan
        FOREIGN KEY (id_plan) REFERENCES planes_membresia(id_plan)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT chk_suscripcion_fechas CHECK (fecha_fin >= fecha_inicio)
) ENGINE=InnoDB;

-- 5. Tabla: pagos (Cobros en S/, adaptado a Yape / Plin / Tarjeta / Efectivo)
CREATE TABLE IF NOT EXISTS pagos (
    id_pago INT AUTO_INCREMENT PRIMARY KEY,
    id_suscripcion INT NOT NULL,
    id_usuario INT NULL,
    monto DECIMAL(8, 2) NOT NULL,
    metodo_pago ENUM('EFECTIVO', 'YAPE', 'PLIN', 'TARJETA') NOT NULL,
    numero_operacion VARCHAR(30) NULL,
    fecha_pago DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_pago_suscripcion
        FOREIGN KEY (id_suscripcion) REFERENCES suscripciones(id_suscripcion)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_pago_usuario
        FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario)
        ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT chk_pago_monto CHECK (monto > 0)
) ENGINE=InnoDB;

-- 6. Tabla: asistencias (Historial de ingresos permitidos y denegados)
CREATE TABLE IF NOT EXISTS asistencias (
    id_asistencia INT AUTO_INCREMENT PRIMARY KEY,
    id_socio INT NOT NULL,
    id_suscripcion INT NULL,
    id_usuario INT NULL,
    fecha_hora_ingreso DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    acceso_permitido BOOLEAN NOT NULL,
    observacion VARCHAR(150) NULL,
    CONSTRAINT fk_asistencia_socio
        FOREIGN KEY (id_socio) REFERENCES socios(id_socio)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_asistencia_suscripcion
        FOREIGN KEY (id_suscripcion) REFERENCES suscripciones(id_suscripcion)
        ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_asistencia_usuario
        FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- Índices para acelerar check-in por DNI y reportes de caja/horas punta
CREATE INDEX idx_suscripciones_socio_vigencia ON suscripciones (id_socio, estado_vigencia, fecha_fin);
CREATE INDEX idx_pagos_fecha_metodo ON pagos (fecha_pago, metodo_pago);
CREATE INDEX idx_asistencias_fecha_acceso ON asistencias (fecha_hora_ingreso, acceso_permitido);

-- Vista útil para validar vigencia real (no depende solo del ENUM almacenado)
CREATE OR REPLACE VIEW v_suscripciones_estado_real AS
SELECT
    s.id_suscripcion,
    s.id_socio,
    s.id_plan,
    s.fecha_inicio,
    s.fecha_fin,
    s.estado_vigencia,
    CASE
        WHEN s.estado_vigencia = 'CONGELADA' THEN 'CONGELADA'
        WHEN s.estado_vigencia = 'VIGENTE' AND s.fecha_fin >= CURDATE() THEN 'VIGENTE'
        ELSE 'VENCIDA'
    END AS estado_real,
    DATEDIFF(s.fecha_fin, CURDATE()) AS dias_restantes
FROM suscripciones s;

-- Planes iniciales de referencia (Soles S/) — Imperium Fitness
INSERT INTO planes_membresia (nombre_plan, duracion_dias, precio, descripcion, activo) VALUES
('Plan 1 Mes', 30, 199.00, 'Acceso completo por 1 mes a musculación, cardio y clases grupales.', TRUE),
('Plan Mes + Anticipado (2 Meses)', 60, 259.90, 'Mes en curso + mes siguiente por adelantado (S/ 129.95/mes).', TRUE),
('Plan 3 Meses', 90, 390.00, 'Trimestre completo en sede contratada + evaluación corporal.', TRUE),
('Plan Semestral VIP', 180, 690.00, '6 meses de acceso integral + opción de congelamiento.', TRUE);
