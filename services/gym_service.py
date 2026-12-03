import re
from datetime import date, datetime, timedelta

DNI_PATTERN = re.compile(r"^\d{8}$")
PHONE_PATTERN = re.compile(r"^\d{9}$")
VALID_METHODS = ("EFECTIVO", "YAPE", "PLIN", "TARJETA")


def _parse_date(val) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    return date.fromisoformat(str(val)[:10])


def sync_expired_subscriptions(db, today_date: date | None = None) -> None:
    hoy = today_date or date.today()
    db.execute(
        """
        UPDATE suscripciones
        SET estado_vigencia = 'VENCIDA'
        WHERE estado_vigencia = 'VIGENTE' AND fecha_fin < ?
        """,
        (hoy.isoformat(),),
    )


def perform_checkin(db, dni: str, usuario_id: int | None = None, today_date: date | None = None) -> dict:
    dni_clean = (dni or "").strip()
    if not DNI_PATTERN.match(dni_clean):
        raise ValueError("El DNI debe tener exactamente 8 dígitos numéricos.")

    hoy = today_date or date.today()
    ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sync_expired_subscriptions(db, hoy)

    socio = db.query_one(
        """
        SELECT id_socio, dni, nombres, apellidos, telefono, correo, fecha_registro, estado
        FROM socios
        WHERE dni = ?
        """,
        (dni_clean,),
    )

    if not socio:
        return {
            "encontrado": False,
            "acceso_permitido": False,
            "dni": dni_clean,
            "motivo": f"El DNI {dni_clean} no está registrado como socio.",
            "fecha_hora": ahora_str,
        }

    nombre_completo = f"{socio['nombres']} {socio['apellidos']}"

    if socio["estado"] != "ACTIVO":
        obs = "Ficha de socio en estado INACTIVO"
        db.execute(
            """
            INSERT INTO asistencias (id_socio, id_suscripcion, id_usuario, fecha_hora_ingreso, acceso_permitido, observacion)
            VALUES (?, NULL, ?, ?, 0, ?)
            """,
            (socio["id_socio"], usuario_id, ahora_str, obs),
        )
        return {
            "encontrado": True,
            "acceso_permitido": False,
            "socio": socio,
            "nombre_completo": nombre_completo,
            "motivo": obs,
            "fecha_hora": ahora_str,
        }

    # Prioridad: VIGENTE más lejana en vencimiento, luego CONGELADA, luego VENCIDA más reciente
    sub = db.query_one(
        """
        SELECT s.id_suscripcion, s.id_plan, s.fecha_inicio, s.fecha_fin, s.estado_vigencia,
               p.nombre_plan, p.duracion_dias, p.precio
        FROM suscripciones s
        JOIN planes_membresia p ON p.id_plan = s.id_plan
        WHERE s.id_socio = ?
        ORDER BY
            CASE s.estado_vigencia
                WHEN 'VIGENTE' THEN 1
                WHEN 'CONGELADA' THEN 2
                ELSE 3
            END ASC,
            s.fecha_fin DESC,
            s.id_suscripcion DESC
        LIMIT 1
        """,
        (socio["id_socio"],),
    )

    if not sub:
        obs = "Socio sin suscripción registrada"
        db.execute(
            """
            INSERT INTO asistencias (id_socio, id_suscripcion, id_usuario, fecha_hora_ingreso, acceso_permitido, observacion)
            VALUES (?, NULL, ?, ?, 0, ?)
            """,
            (socio["id_socio"], usuario_id, ahora_str, obs),
        )
        return {
            "encontrado": True,
            "acceso_permitido": False,
            "socio": socio,
            "nombre_completo": nombre_completo,
            "motivo": obs,
            "fecha_hora": ahora_str,
        }

    fecha_fin = _parse_date(sub["fecha_fin"])

    if sub["estado_vigencia"] == "VIGENTE" and fecha_fin >= hoy:
        dias_restantes = (fecha_fin - hoy).days
        alerta_por_vencer = dias_restantes <= 5
        if dias_restantes == 0:
            obs = "Ingreso regular (vence HOY)"
        elif alerta_por_vencer:
            obs = f"Ingreso regular (vence en {dias_restantes} día(s))"
        else:
            obs = "Ingreso regular"

        # Evitar doble registro si el socio marca dos veces seguidas en menos de 2 minutos
        ultimo_ok = db.query_one(
            """
            SELECT fecha_hora_ingreso
            FROM asistencias
            WHERE id_socio = ? AND acceso_permitido = 1
            ORDER BY fecha_hora_ingreso DESC, id_asistencia DESC
            LIMIT 1
            """,
            (socio["id_socio"],),
        )
        duplicado_reciente = False
        if ultimo_ok and ultimo_ok.get("fecha_hora_ingreso"):
            try:
                ultimo_dt = datetime.strptime(str(ultimo_ok["fecha_hora_ingreso"])[:19], "%Y-%m-%d %H:%M:%S")
                if 0 <= (datetime.now() - ultimo_dt).total_seconds() < 120:
                    duplicado_reciente = True
            except ValueError:
                pass

        if not duplicado_reciente:
            db.execute(
                """
                INSERT INTO asistencias (id_socio, id_suscripcion, id_usuario, fecha_hora_ingreso, acceso_permitido, observacion)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (socio["id_socio"], sub["id_suscripcion"], usuario_id, ahora_str, obs),
            )
        return {
            "encontrado": True,
            "acceso_permitido": True,
            "duplicado_reciente": duplicado_reciente,
            "socio": socio,
            "nombre_completo": nombre_completo,
            "suscripcion": sub,
            "dias_restantes": dias_restantes,
            "alerta_por_vencer": alerta_por_vencer,
            "motivo": "Ingreso ya registrado hace un momento" if duplicado_reciente else obs,
            "fecha_hora": ahora_str,
        }

    if sub["estado_vigencia"] == "CONGELADA":
        obs = "Membresía congelada temporalmente"
    else:
        dias_vencidos = max((hoy - fecha_fin).days, 1)
        obs = f"Membresía vencida hace {dias_vencidos} día(s)"

    db.execute(
        """
        INSERT INTO asistencias (id_socio, id_suscripcion, id_usuario, fecha_hora_ingreso, acceso_permitido, observacion)
        VALUES (?, ?, ?, ?, 0, ?)
        """,
        (socio["id_socio"], sub["id_suscripcion"], usuario_id, ahora_str, obs),
    )
    return {
        "encontrado": True,
        "acceso_permitido": False,
        "socio": socio,
        "nombre_completo": nombre_completo,
        "suscripcion": sub,
        "motivo": obs,
        "fecha_hora": ahora_str,
    }


def list_recent_checkins(db, limit: int = 20) -> list[dict]:
    return db.query_all(
        """
        SELECT a.id_asistencia, a.fecha_hora_ingreso, a.acceso_permitido, a.observacion,
               s.id_socio, s.dni, s.nombres, s.apellidos,
               u.nombre_completo AS validado_por
        FROM asistencias a
        JOIN socios s ON s.id_socio = a.id_socio
        LEFT JOIN usuarios u ON u.id_usuario = a.id_usuario
        ORDER BY a.fecha_hora_ingreso DESC, a.id_asistencia DESC
        LIMIT ?
        """,
        (limit,),
    )


def create_socio(db, payload: dict) -> int:
    dni = (payload.get("dni") or "").strip()
    nombres = (payload.get("nombres") or "").strip()
    apellidos = (payload.get("apellidos") or "").strip()
    telefono = (payload.get("telefono") or "").strip() or None
    correo = (payload.get("correo") or "").strip() or None
    estado = (payload.get("estado") or "ACTIVO").strip().upper()

    if not DNI_PATTERN.match(dni):
        raise ValueError("El DNI debe contener exactamente 8 dígitos numéricos.")
    if telefono and not PHONE_PATTERN.match(telefono):
        raise ValueError("El número de celular debe tener exactamente 9 dígitos numéricos.")
    if not nombres or not apellidos:
        raise ValueError("Nombres y apellidos son obligatorios.")
    if estado not in ("ACTIVO", "INACTIVO"):
        raise ValueError("Estado inválido.")

    existente = db.query_one("SELECT id_socio FROM socios WHERE dni = ?", (dni,))
    if existente:
        raise ValueError(f"Ya existe un socio registrado con el DNI {dni}.")

    fecha_registro = payload.get("fecha_registro") or date.today().isoformat()
    return db.execute(
        """
        INSERT INTO socios (dni, nombres, apellidos, telefono, correo, fecha_registro, estado)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (dni, nombres, apellidos, telefono, correo, fecha_registro, estado),
    )


def update_socio(db, id_socio: int, payload: dict) -> None:
    socio = db.query_one("SELECT * FROM socios WHERE id_socio = ?", (id_socio,))
    if not socio:
        raise ValueError("Socio no encontrado.")

    dni = (payload.get("dni") or socio["dni"]).strip()
    nombres = (payload.get("nombres") or "").strip()
    apellidos = (payload.get("apellidos") or "").strip()
    telefono = (payload.get("telefono") or "").strip() or None
    correo = (payload.get("correo") or "").strip() or None
    estado = (payload.get("estado") or socio["estado"]).strip().upper()

    if not DNI_PATTERN.match(dni):
        raise ValueError("El DNI debe contener exactamente 8 dígitos numéricos.")
    if telefono and not PHONE_PATTERN.match(telefono):
        raise ValueError("El número de celular debe tener exactamente 9 dígitos numéricos.")
    if not nombres or not apellidos:
        raise ValueError("Nombres y apellidos son obligatorios.")
    if estado not in ("ACTIVO", "INACTIVO"):
        raise ValueError("Estado inválido.")

    duplicado = db.query_one(
        "SELECT id_socio FROM socios WHERE dni = ? AND id_socio <> ?", (dni, id_socio)
    )
    if duplicado:
        raise ValueError(f"Otro socio ya tiene registrado el DNI {dni}.")

    db.execute(
        """
        UPDATE socios
        SET dni = ?, nombres = ?, apellidos = ?, telefono = ?, correo = ?, estado = ?
        WHERE id_socio = ?
        """,
        (dni, nombres, apellidos, telefono, correo, estado, id_socio),
    )


def list_socios_with_status(
    db, search: str = "", estado_filter: str = "", vigencia_filter: str = ""
) -> list[dict]:
    hoy = date.today()
    sync_expired_subscriptions(db, hoy)

    sql = """
        SELECT s.*,
               sub.id_suscripcion,
               sub.fecha_inicio,
               sub.fecha_fin,
               sub.estado_vigencia,
               p.nombre_plan
        FROM socios s
        LEFT JOIN suscripciones sub ON sub.id_suscripcion = (
            SELECT s2.id_suscripcion
            FROM suscripciones s2
            WHERE s2.id_socio = s.id_socio
            ORDER BY
                CASE s2.estado_vigencia
                    WHEN 'VIGENTE' THEN 1
                    WHEN 'CONGELADA' THEN 2
                    ELSE 3
                END ASC,
                s2.fecha_fin DESC,
                s2.id_suscripcion DESC
            LIMIT 1
        )
        LEFT JOIN planes_membresia p ON p.id_plan = sub.id_plan
        WHERE 1 = 1
    """
    params = []
    if search:
        like = f"%{search.strip()}%"
        sql += " AND (s.dni LIKE ? OR s.nombres LIKE ? OR s.apellidos LIKE ?)"
        params.extend([like, like, like])
    if estado_filter in ("ACTIVO", "INACTIVO"):
        sql += " AND s.estado = ?"
        params.append(estado_filter)

    sql += " ORDER BY s.id_socio DESC"
    rows = db.query_all(sql, tuple(params))

    for r in rows:
        if r.get("fecha_fin"):
            fin = _parse_date(r["fecha_fin"])
            r["dias_restantes"] = (fin - hoy).days
        else:
            r["dias_restantes"] = None

    vf = (vigencia_filter or "").strip().upper()
    if vf == "VIGENTE":
        rows = [r for r in rows if r.get("estado_vigencia") == "VIGENTE"]
    elif vf == "POR_VENCER":
        rows = [
            r for r in rows
            if r.get("estado_vigencia") == "VIGENTE"
            and r.get("dias_restantes") is not None
            and 0 <= r["dias_restantes"] <= 7
        ]
    elif vf in ("VENCIDA", "CONGELADA"):
        rows = [r for r in rows if r.get("estado_vigencia") == vf]
    elif vf == "SIN_PLAN":
        rows = [r for r in rows if not r.get("estado_vigencia")]

    return rows


def create_subscription_and_payment(
    db,
    id_socio: int,
    id_plan: int,
    fecha_inicio_str: str | None,
    metodo_pago: str,
    numero_operacion: str | None,
    id_usuario: int,
    monto_override: float | None = None,
) -> dict:
    socio = db.query_one("SELECT * FROM socios WHERE id_socio = ?", (id_socio,))
    if not socio:
        raise ValueError("Socio no encontrado.")
    if socio["estado"] != "ACTIVO":
        raise ValueError("No se puede emitir una suscripción a un socio INACTIVO.")

    usuario = db.query_one("SELECT id_usuario, activo FROM usuarios WHERE id_usuario = ?", (id_usuario,))
    if not usuario or not usuario["activo"]:
        raise ValueError("Tu sesión de usuario ya no es válida. Vuelve a iniciar sesión.")

    plan = db.query_one("SELECT * FROM planes_membresia WHERE id_plan = ?", (id_plan,))
    if not plan or not plan["activo"]:
        raise ValueError("El plan seleccionado no existe o está inactivo.")

    metodo = (metodo_pago or "").strip().upper()
    if metodo not in VALID_METHODS:
        raise ValueError("Método de pago inválido.")

    op_clean = (numero_operacion or "").strip() or None
    if metodo in ("YAPE", "PLIN", "TARJETA") and not op_clean:
        raise ValueError(f"El método {metodo} requiere un número de operación para verificación.")

    fecha_inicio = _parse_date(fecha_inicio_str) if fecha_inicio_str else date.today()
    fecha_fin = fecha_inicio + timedelta(days=int(plan["duracion_dias"]))
    monto = float(monto_override) if monto_override is not None else float(plan["precio"])
    if monto <= 0:
        raise ValueError("El monto del pago debe ser mayor a S/ 0.00.")

    sub_id = db.execute(
        """
        INSERT INTO suscripciones (id_socio, id_plan, fecha_inicio, fecha_fin, estado_vigencia, fecha_congelacion)
        VALUES (?, ?, ?, ?, 'VIGENTE', NULL)
        """,
        (id_socio, id_plan, fecha_inicio.isoformat(), fecha_fin.isoformat()),
    )

    ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pago_id = db.execute(
        """
        INSERT INTO pagos (id_suscripcion, id_usuario, monto, metodo_pago, numero_operacion, fecha_pago)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (sub_id, id_usuario, monto, metodo, op_clean, ahora_str),
    )

    return {
        "id_suscripcion": sub_id,
        "id_pago": pago_id,
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "monto": monto,
        "metodo_pago": metodo,
    }


def toggle_freeze_subscription(db, id_suscripcion: int, today_date: date | None = None) -> dict:
    hoy = today_date or date.today()
    sub = db.query_one("SELECT * FROM suscripciones WHERE id_suscripcion = ?", (id_suscripcion,))
    if not sub:
        raise ValueError("Suscripción no encontrada.")

    if sub["estado_vigencia"] == "VIGENTE":
        db.execute(
            """
            UPDATE suscripciones
            SET estado_vigencia = 'CONGELADA', fecha_congelacion = ?
            WHERE id_suscripcion = ?
            """,
            (hoy.isoformat(), id_suscripcion),
        )
        return {"estado_vigencia": "CONGELADA", "fecha_fin": str(sub["fecha_fin"])}

    if sub["estado_vigencia"] == "CONGELADA":
        f_cong = _parse_date(sub["fecha_congelacion"]) if sub["fecha_congelacion"] else hoy
        dias_congelados = max((hoy - f_cong).days, 0)
        nueva_fin = _parse_date(sub["fecha_fin"]) + timedelta(days=dias_congelados)
        nuevo_estado = "VIGENTE" if nueva_fin >= hoy else "VENCIDA"
        db.execute(
            """
            UPDATE suscripciones
            SET estado_vigencia = ?, fecha_fin = ?, fecha_congelacion = NULL
            WHERE id_suscripcion = ?
            """,
            (nuevo_estado, nueva_fin.isoformat(), id_suscripcion),
        )
        return {
            "estado_vigencia": nuevo_estado,
            "fecha_fin": nueva_fin.isoformat(),
            "dias_restituidos": dias_congelados,
        }

    raise ValueError("Solo se pueden congelar o reactivar suscripciones VIGENTES o CONGELADAS.")


def get_dashboard_metrics(db, fecha_desde: str | None = None, fecha_hasta: str | None = None) -> dict:
    hoy = date.today()
    sync_expired_subscriptions(db, hoy)

    inicio_mes = hoy.replace(day=1).isoformat()
    hoy_str = hoy.isoformat()
    f_desde = fecha_desde or inicio_mes
    f_hasta = fecha_hasta or hoy_str

    socios_activos = db.query_one(
        "SELECT COUNT(*) AS total FROM socios WHERE estado = 'ACTIVO'"
    )["total"]

    suscripciones_vigentes = db.query_one(
        "SELECT COUNT(*) AS total FROM suscripciones WHERE estado_vigencia = 'VIGENTE' AND fecha_fin >= ?",
        (hoy_str,),
    )["total"]

    limite_7 = (hoy + timedelta(days=7)).isoformat()
    por_vencer_rows = db.query_all(
        """
        SELECT sub.id_suscripcion, sub.fecha_fin, sub.estado_vigencia,
               s.id_socio, s.dni, s.nombres, s.apellidos, s.telefono,
               p.nombre_plan
        FROM suscripciones sub
        JOIN socios s ON s.id_socio = sub.id_socio
        JOIN planes_membresia p ON p.id_plan = sub.id_plan
        WHERE sub.estado_vigencia = 'VIGENTE'
          AND sub.fecha_fin BETWEEN ? AND ?
          AND s.estado = 'ACTIVO'
        ORDER BY sub.fecha_fin ASC
        """,
        (hoy_str, limite_7),
    )
    for r in por_vencer_rows:
        r["dias_restantes"] = (_parse_date(r["fecha_fin"]) - hoy).days

    ingresos_hoy = db.query_one(
        """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE substr(fecha_pago, 1, 10) = ?
        """
        if db.engine == "sqlite"
        else """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE DATE(fecha_pago) = ?
        """,
        (hoy_str,),
    )["total"]

    ingresos_mes = db.query_one(
        """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE substr(fecha_pago, 1, 10) >= ?
        """
        if db.engine == "sqlite"
        else """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE DATE(fecha_pago) >= ?
        """,
        (inicio_mes,),
    )["total"]

    ingresos_rango = db.query_one(
        """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE substr(fecha_pago, 1, 10) BETWEEN ? AND ?
        """
        if db.engine == "sqlite"
        else """
        SELECT COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE DATE(fecha_pago) BETWEEN ? AND ?
        """,
        (f_desde, f_hasta),
    )["total"]

    metodos_rows = db.query_all(
        """
        SELECT metodo_pago, COUNT(*) AS cantidad, COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE substr(fecha_pago, 1, 10) BETWEEN ? AND ?
        GROUP BY metodo_pago
        ORDER BY total DESC
        """
        if db.engine == "sqlite"
        else """
        SELECT metodo_pago, COUNT(*) AS cantidad, COALESCE(SUM(monto), 0) AS total
        FROM pagos
        WHERE DATE(fecha_pago) BETWEEN ? AND ?
        GROUP BY metodo_pago
        ORDER BY total DESC
        """,
        (f_desde, f_hasta),
    )

    asistencias_hoy = db.query_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN acceso_permitido = 1 THEN 1 ELSE 0 END), 0) AS permitidos,
            COALESCE(SUM(CASE WHEN acceso_permitido = 0 THEN 1 ELSE 0 END), 0) AS denegados
        FROM asistencias
        WHERE substr(fecha_hora_ingreso, 1, 10) = ?
        """
        if db.engine == "sqlite"
        else """
        SELECT
            COALESCE(SUM(CASE WHEN acceso_permitido = 1 THEN 1 ELSE 0 END), 0) AS permitidos,
            COALESCE(SUM(CASE WHEN acceso_permitido = 0 THEN 1 ELSE 0 END), 0) AS denegados
        FROM asistencias
        WHERE DATE(fecha_hora_ingreso) = ?
        """,
        (hoy_str,),
    )

    horas_raw = db.query_all(
        """
        SELECT CAST(strftime('%H', fecha_hora_ingreso) AS INTEGER) AS hora, COUNT(*) AS cantidad
        FROM asistencias
        WHERE acceso_permitido = 1
          AND substr(fecha_hora_ingreso, 1, 10) BETWEEN ? AND ?
        GROUP BY hora
        ORDER BY hora ASC
        """
        if db.engine == "sqlite"
        else """
        SELECT HOUR(fecha_hora_ingreso) AS hora, COUNT(*) AS cantidad
        FROM asistencias
        WHERE acceso_permitido = 1
          AND DATE(fecha_hora_ingreso) BETWEEN ? AND ?
        GROUP BY hora
        ORDER BY hora ASC
        """,
        (f_desde, f_hasta),
    )
    horas_map = {int(r["hora"]): int(r["cantidad"]) for r in horas_raw}
    horas_punta = [
        {"hora": h, "etiqueta": f"{h:02d}:00", "cantidad": horas_map.get(h, 0)}
        for h in range(6, 23)
    ]

    hora_pico = max(horas_punta, key=lambda x: x["cantidad"], default={"etiqueta": "--:--", "cantidad": 0})

    hace_15 = (hoy - timedelta(days=15)).isoformat()
    vencidos_recientes = db.query_all(
        """
        SELECT sub.id_suscripcion, sub.fecha_fin,
               s.id_socio, s.dni, s.nombres, s.apellidos, s.telefono,
               p.nombre_plan
        FROM suscripciones sub
        JOIN socios s ON s.id_socio = sub.id_socio
        JOIN planes_membresia p ON p.id_plan = sub.id_plan
        WHERE sub.estado_vigencia = 'VENCIDA'
          AND sub.fecha_fin BETWEEN ? AND ?
          AND s.estado = 'ACTIVO'
          AND NOT EXISTS (
              SELECT 1 FROM suscripciones s2
              WHERE s2.id_socio = s.id_socio
                AND s2.estado_vigencia IN ('VIGENTE', 'CONGELADA')
          )
        ORDER BY sub.fecha_fin DESC
        """,
        (hace_15, hoy_str),
    )
    for v in vencidos_recientes:
        v["dias_vencidos"] = max((hoy - _parse_date(v["fecha_fin"])).days, 1)

    return {
        "rango": {"desde": f_desde, "hasta": f_hasta},
        "kpis": {
            "socios_activos": socios_activos,
            "suscripciones_vigentes": suscripciones_vigentes,
            "por_vencer": len(por_vencer_rows),
            "vencidos_recientes": len(vencidos_recientes),
            "ingresos_hoy": round(float(ingresos_hoy), 2),
            "ingresos_mes": round(float(ingresos_mes), 2),
            "ingresos_rango": round(float(ingresos_rango), 2),
            "asistencias_hoy_permitidas": int(asistencias_hoy["permitidos"]),
            "asistencias_hoy_denegadas": int(asistencias_hoy["denegados"]),
            "hora_pico": hora_pico,
        },
        "ingresos_por_metodo": metodos_rows,
        "horas_punta": horas_punta,
        "socios_por_vencer": por_vencer_rows,
        "socios_vencidos_recientes": vencidos_recientes,
    }


def delete_usuario(db, target_user_id: int, acting_user_id: int) -> None:
    target = db.query_one(
        "SELECT id_usuario, rol, nombre_completo FROM usuarios WHERE id_usuario = ?",
        (target_user_id,),
    )
    if not target:
        raise ValueError("Usuario no encontrado.")
    if target_user_id == acting_user_id:
        raise ValueError("No puedes eliminar tu propia cuenta en sesión.")
    if target["rol"] == "ADMIN" and acting_user_id != 1:
        raise ValueError("Solo el Administrador General puede eliminar a otros administradores.")

    db.execute("UPDATE pagos SET id_usuario = NULL WHERE id_usuario = ?", (target_user_id,))
    db.execute("UPDATE asistencias SET id_usuario = NULL WHERE id_usuario = ?", (target_user_id,))
    db.execute("DELETE FROM usuarios WHERE id_usuario = ?", (target_user_id,))


def delete_socio(db, id_socio: int) -> None:
    socio = db.query_one("SELECT id_socio FROM socios WHERE id_socio = ?", (id_socio,))
    if not socio:
        raise ValueError("Socio no encontrado.")

    db.execute("DELETE FROM asistencias WHERE id_socio = ?", (id_socio,))
    db.execute(
        "DELETE FROM pagos WHERE id_suscripcion IN (SELECT id_suscripcion FROM suscripciones WHERE id_socio = ?)",
        (id_socio,),
    )
    db.execute("DELETE FROM suscripciones WHERE id_socio = ?", (id_socio,))
    db.execute("DELETE FROM socios WHERE id_socio = ?", (id_socio,))
