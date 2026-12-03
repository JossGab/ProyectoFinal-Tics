# Imperium Fitness — Sistema de Control de Membresías y Asistencias

Proyecto Final de **Introducción a las TIC (UTP)** — Caso 3: Control de membresías y asistencia en gimnasios (MYPE Perú).

## Características implementadas
- **Base de datos relacional normalizada (6 tablas):** `usuarios`, `socios`, `planes_membresia`, `suscripciones`, `pagos` y `asistencias`.
  - Incluye **baja lógica (`activo`)** en `usuarios` para preservar el historial de pagos.
  - Incluye validación real de vigencia (`estado_vigencia = 'VIGENTE' AND fecha_fin >= hoy`) con sincronización automática de planes caducados y soporte para **congelamiento (`CONGELADA`)** con restitución de días.
  - Soporta métodos de pago locales (`EFECTIVO`, `YAPE`, `PLIN`, `TARJETA`) exigiendo `numero_operacion` en pagos digitales/tarjeta.
- **Control de acceso por roles:** `ADMIN` (gestión completa, planes, usuarios, exportación CSV) y `RECEPCION` (check-in, socios, renovaciones, cobros).
- **Check-in rápido por DNI (8 dígitos):** Alerta visual verde (`ACCESO PERMITIDO` + días restantes) o roja (`ACCESO DENEGADO` + motivo + botón directo de renovación) registrando cada intento en `asistencias`.
- **Dashboard y Horas Punta:** Ingresos en Soles (`S/`), distribución por método de pago, alertas de vencimiento próximo (con acceso directo a WhatsApp) y gráfico de barras de horas punta (06:00–22:00).

## Cómo ejecutar la aplicación (SQLite listo para usar)
1. Abre una terminal en `d:\Proyecto final Tics` o ejecuta doble clic en `iniciar_app.bat`.
2. Con el entorno virtual ya instalado:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Abre en tu navegador: `http://127.0.0.1:5000`

### Credenciales de demostración
- **Administrador (`ADMIN`):** `admin@imperium.pe` / `Admin123!`

## Cómo usar con MySQL Workbench / phpMyAdmin
1. Ejecuta el script [`database/schema_mysql.sql`](database/schema_mysql.sql) en MySQL Workbench o phpMyAdmin para crear la base de datos `gimnasio_tic`.
2. Si deseas que la app Flask se conecte a MySQL en lugar de SQLite, copia `.env.example` a `.env` y configura `DB_ENGINE=mysql` con tus credenciales.

## Ejecutar pruebas automatizadas
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
