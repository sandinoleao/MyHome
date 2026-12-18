"""MyHome: controle de aparelhos Tasmota (MQTT e HTTP) com página web, usuários e API para o app."""
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, session,
                   stream_with_context, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

from . import db, scheduler
from . import tasmota as tm
from . import cloud
from . import smartthings as stc
from .hub import Hub
from .icons import ICONS, svg

VERSION = "1.5.0"

USERNAME = re.compile(r"^[A-Za-z0-9._-]{2,32}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}(:\d{1,5})?$")
MAX_POINTS = 1500
ICONS_JSON = Markup(json.dumps(ICONS).replace("</", "<\\/"))


def _env(name: str, default: str = "") -> str:
    """Variáveis de ambiente MYHOME_*."""
    return os.environ.get(f"MYHOME_{name}") or default


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        TIMEZONE=os.environ.get("TZ", "America/Sao_Paulo"),
        INITIAL_USER=_env("USER", "admin"),
        INITIAL_PASSWORD=_env("PASSWORD"),
        MQTT_CLIENT_ID=_env("MQTT_CLIENT_ID", "myhome"),
        DISCOVERY_PREFIX=_env("DISCOVERY_PREFIX", "tasmota/discovery"),
        GROUP_TOPIC=_env("GROUP_TOPIC", "tasmotas"),
        HISTORY_DAYS=int(_env("HISTORY_DAYS", "365")),
        START_HUB=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    if config:
        app.config.update(config)
    if not app.config.get("DATABASE"):
        app.config["DATABASE"] = db.default_path()

    os.makedirs(os.path.dirname(os.path.abspath(app.config["DATABASE"])), exist_ok=True)
    db.init(app.config["DATABASE"])
    with db.connect(app.config["DATABASE"]) as conn:
        app.secret_key = _secret_key(conn)
        _ensure_admin(app, conn)
        broker = load_broker(conn)
        thinq_cfg = load_thinq(conn)
        st_cfg = load_smartthings(conn)

    tz = ZoneInfo(app.config["TIMEZONE"])
    hub = Hub(app.config["DATABASE"], mqtt={
        **broker, "client_id": app.config["MQTT_CLIENT_ID"],
        "discovery_prefix": app.config["DISCOVERY_PREFIX"], "group_topic": app.config["GROUP_TOPIC"],
    }, history_days=app.config["HISTORY_DAYS"], publish=app.config.get("MQTT_PUBLISH"),
        http_get=app.config.get("HTTP_GET"), thinq=thinq_cfg, thinq_http=app.config.get("THINQ_HTTP"),
        smartthings=st_cfg, st_http=app.config.get("ST_HTTP"))
    app.extensions["myhome_hub"] = hub
    if app.config["START_HUB"]:
        hub.start()
        scheduler.start(hub, app.config["DATABASE"], tz)
    failures: dict[str, list[float]] = {}

    # ------------------------------------------------------------------ utilitários

    def get_db():
        if "db" not in g:
            g.db = db.connect(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def throttled(ip: str) -> bool:
        """Mais de 10 tentativas erradas em 5 minutos bloqueia o IP por um tempo."""
        now = time.time()
        recent = [t for t in failures.get(ip, []) if now - t < 300]
        failures[ip] = recent
        return len(recent) >= 10

    def fail(ip: str) -> None:
        failures.setdefault(ip, []).append(time.time())

    def check_login(username: str, password: str) -> dict | None:
        row = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            return dict(row)
        fail(request.remote_addr or "?")
        return None

    def current_user() -> dict | None:
        if "user_id" not in session:
            return None
        row = get_db().execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        return dict(row) if row else None

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            g.user = current_user()
            if not g.user:
                session.clear()
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)
        return wrapped

    def admin_required(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not g.user["is_admin"]:
                abort(403)
            return view(*args, **kwargs)
        return wrapped

    def api_auth(admin: bool = False):
        """API: chave no cabeçalho "Authorization: Bearer <chave>" (app) ou a sessão da página.

        Pela sessão, pedidos que alteram algo precisam do cabeçalho X-CSRF-Token.
        """
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                ip = request.remote_addr or "?"
                header = request.headers.get("Authorization", "")
                if header.lower().startswith("bearer "):
                    if throttled(ip):
                        return jsonify(error="muitas tentativas; aguarde alguns minutos"), 429
                    key = header[7:].strip()
                    conn = get_db()
                    row = conn.execute(
                        """SELECT k.id AS key_id, u.* FROM api_keys k JOIN users u ON u.id = k.user_id
                           WHERE k.key_hash = ?""", (_hash_key(key),)).fetchone() if key else None
                    if not row:
                        fail(ip)
                        return jsonify(error="chave de API inválida"), 401, {"WWW-Authenticate": 'Bearer realm="MyHome"'}
                    conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (_now(), row["key_id"]))
                    conn.commit()
                    g.user = dict(row)
                else:
                    g.user = current_user()
                    if not g.user:
                        return jsonify(error="não autenticado"), 401
                    if request.method not in ("GET", "HEAD") and not hmac.compare_digest(
                            request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")):
                        return jsonify(error="sessão expirada; recarregue a página"), 400
                if admin and not g.user["is_admin"]:
                    return jsonify(error="só administradores"), 403
                return view(*args, **kwargs)
            return wrapped
        return decorator

    def new_api_key(user_id: int, name: str) -> str:
        key = "mhk_" + secrets.token_urlsafe(32)
        conn = get_db()
        conn.execute("INSERT INTO api_keys (user_id, name, key_hash, created_at) VALUES (?, ?, ?, ?)",
                     (user_id, name[:60] or "App MyHome", _hash_key(key), _now()))
        conn.commit()
        return key

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST" and not request.path.startswith("/api/"):
            sent = request.form.get("csrf", "")
            if not hmac.compare_digest(sent, session.get("csrf", "")):
                abort(400, "Formulário expirado. Recarregue a página.")

    def local_time(iso: str) -> datetime:
        return datetime.fromisoformat(iso).astimezone(tz)

    def who() -> str:
        return g.user["name"] or g.user["username"]

    @app.context_processor
    def inject():
        user = g.get("user")
        return {"csrf_token": csrf_token, "version": VERSION, "timezone": app.config["TIMEZONE"],
                "me": user if user and "username" in user else None,
                "icon": lambda name, size=24, cls="icon": Markup(svg(name, size, cls)),
                "icons_json": ICONS_JSON,
                "mqtt_connected": hub.connected, "mqtt_configured": bool(hub.cfg["host"]) or hub.connected}

    @app.template_filter("dt")
    def format_dt(iso: str) -> str:
        return local_time(iso).strftime("%d/%m/%Y %H:%M") if iso else "—"

    @app.template_filter("days")
    def format_days(days: str) -> str:
        return scheduler.describe_days(days)

    # ------------------------------------------------------------------ dados

    def rooms() -> list[dict]:
        return [dict(r) for r in get_db().execute("SELECT * FROM rooms ORDER BY position, name")]

    def device_or_404(device_id: int) -> dict:
        dev = hub.get_public(device_id)
        if not dev:
            abort(404)
        return dev

    def history(device_id: int, key: str, since: datetime) -> list[list]:
        rows = get_db().execute(
            "SELECT at, value FROM history WHERE device_id = ? AND key = ? AND at >= ? ORDER BY at",
            (device_id, key, since.isoformat(timespec="seconds"))).fetchall()
        points = [[r["at"], r["value"]] for r in rows]
        if len(points) > MAX_POINTS and not key.startswith("POWER"):
            step = len(points) / MAX_POINTS
            points = [points[int(i * step)] for i in range(MAX_POINTS)] + [points[-1]]
        return points

    def history_keys(device_id: int) -> list[dict]:
        keys = [r["key"] for r in get_db().execute(
            "SELECT DISTINCT key FROM history WHERE device_id = ?", (device_id,))]
        dev = hub.get_public(device_id) or {"relays": [], "sensors": []}
        relay_names = {f"POWER{r['index']}": r["name"] for r in dev["relays"]}
        known = {s_["key"]: s_ for s_ in dev.get("sensors", [])}
        out = []
        for k in sorted(keys, key=lambda k: (k.startswith("POWER"), tm.sensor_order(k))):
            if k.startswith("POWER"):
                out.append({"key": k, "name": relay_names.get(k, k), "unit": "", "step": True})
            elif dev.get("source") in ("thinq", "smartthings"):
                s_ = known.get(k)
                if s_:
                    out.append({"key": k, "name": s_["name"], "unit": s_["unit"], "step": False})
            else:
                name, unit = tm.sensor_label(k)
                source = k.split(".")[0] if "." in k else ""
                out.append({"key": k, "name": f"{name} ({source})" if source and source != "ENERGY" else name,
                            "unit": unit, "step": False})
        return out

    def energy_days(days: int) -> dict:
        """Consumo por dia (kWh) de cada aparelho com medição de energia: o maior "Today" de cada dia local."""
        start_local = (datetime.now(tz) - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        since = start_local.astimezone(timezone.utc).isoformat(timespec="seconds")
        rows = get_db().execute(
            "SELECT device_id, at, value FROM history WHERE key = 'ENERGY.Today' AND at >= ?", (since,)).fetchall()
        labels = [(start_local + timedelta(days=i)).date().isoformat() for i in range(days)]
        per: dict[int, dict[str, float]] = {}
        for r in rows:
            day = local_time(r["at"]).date().isoformat()
            d = per.setdefault(r["device_id"], {})
            d[day] = max(d.get(day, 0.0), r["value"])
        devices = []
        for dev in hub.list_public():
            if dev["energy"] is None and dev["id"] not in per:
                continue
            series = [round(per.get(dev["id"], {}).get(day, 0.0), 3) for day in labels]
            devices.append({"id": dev["id"], "name": dev["name"], "room": dev["room"], "energy": dev["energy"],
                            "online": dev["online"], "days": series, "total": round(sum(series), 3)})
        devices.sort(key=lambda d: -d["total"])
        return {"days": labels, "devices": devices,
                "total": round(sum(d["total"] for d in devices), 3),
                "power": round(sum((d["energy"] or {}).get("power") or 0 for d in devices), 1)}

    def logbook(limit: int = 200, device_id: int | None = None, before: int | None = None) -> list[dict]:
        sql = """SELECT l.*, d.name AS dname, d.topic FROM logbook l LEFT JOIN devices d ON d.id = l.device_id
                 WHERE 1 = 1"""
        args: list = []
        if device_id:
            sql += " AND l.device_id = ?"
            args.append(device_id)
        if before:
            sql += " AND l.id < ?"
            args.append(before)
        sql += f" ORDER BY l.id DESC LIMIT {int(limit)}"
        return [{"id": r["id"], "at": r["at"], "device_id": r["device_id"], "text": r["text"]}
                for r in get_db().execute(sql, args)]

    def schedules_list() -> list[dict]:
        names = {d["id"]: d["name"] for d in hub.list_public()}
        out = []
        for r in get_db().execute("SELECT * FROM schedules ORDER BY time, id"):
            s = dict(r)
            s["device_name"] = names.get(s["device_id"], "?")
            s["enabled"] = bool(s["enabled"])
            s["days_text"] = scheduler.describe_days(s["days"])
            s["action"] = describe_action(s["command"], s["value"])
            out.append(s)
        return out

    def save_schedule(data: dict) -> tuple[int | None, str]:
        """Valida e grava um agendamento; devolve (id, erro)."""
        try:
            device_id = int(data.get("device_id") or 0)
        except (TypeError, ValueError):
            device_id = 0
        if not hub.get_public(device_id):
            return None, "Escolha o aparelho."
        t = str(data.get("time", "")).strip()
        if not HHMM.match(t):
            return None, "Horário inválido (use HH:MM)."
        days = data.get("days")
        if isinstance(days, list):
            days = "".join(sorted({str(d) for d in days if str(d) in "0123456" and len(str(d)) == 1}))
        days = str(days or "")
        if not days or not re.fullmatch(r"[0-6]{1,7}", days):
            return None, "Escolha pelo menos um dia."
        command, value = action_to_command(data)
        if not command or not tm.command_allowed(command, value, is_admin=True):
            return None, "Ação inválida."
        name = clean_name(data.get("name"))
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO schedules (name, device_id, command, value, time, days, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (name, device_id, command, value, t, days, _now()))
        conn.commit()
        return cur.lastrowid, ""

    # ------------------------------------------------------------------ autenticação

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            if throttled(request.remote_addr or "?"):
                flash("Muitas tentativas. Aguarde alguns minutos.")
            else:
                user = check_login(request.form.get("username", "").strip(), request.form.get("password", ""))
                if user:
                    session.clear()
                    session.permanent = True
                    session["user_id"] = user["id"]
                    target = request.args.get("next", "")
                    return redirect(target if target.startswith("/") and not target.startswith("//") else url_for("index"))
                flash("Usuário ou senha inválidos.")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ------------------------------------------------------------------ páginas

    @app.get("/")
    @login_required
    def index():
        return render_template("index.html", page="overview")

    @app.get("/dispositivos")
    @login_required
    def devices():
        ignored = [d for d in hub.list_public(include_ignored=True) if hub.devices[d["id"]]["ignored"]] \
            if g.user["is_admin"] else []
        return render_template("devices.html", page="devices", rooms=rooms(), ignored=ignored)

    @app.get("/dispositivos/<int:device_id>")
    @login_required
    def device(device_id):
        dev = device_or_404(device_id)
        relay_custom = hub.devices[device_id]["relay_names"]
        info = hub.devices[device_id]["info"]
        relay_auto = {r["index"]: r["type"] for r in info.get("relays", [])}
        return render_template("device.html", page="devices", dev=dev, rooms=rooms(), relay_custom=relay_custom,
                               relay_auto=relay_auto, relay_kinds=info.get("relay_kinds") or {},
                               custom_name=hub.devices[device_id]["name"],
                               keys=history_keys(device_id), log=logbook(30, device_id),
                               schedules=[s for s in schedules_list() if s["device_id"] == device_id])

    @app.post("/dispositivos/<int:device_id>")
    @admin_required
    def update_device(device_id):
        device_or_404(device_id)
        room = request.form.get("room_id", "")
        room_id = int(room) if room.isdigit() and any(r["id"] == int(room) for r in rooms()) else None
        relay_names = {}
        for k, v in request.form.items():
            if k.startswith("relay_") and k[6:].isdigit() and clean_name(v):
                relay_names[k[6:]] = clean_name(v)
        conn = get_db()
        conn.execute("UPDATE devices SET name = ?, room_id = ?, hidden = ?, relay_names = ? WHERE id = ?",
                     (clean_name(request.form.get("name")), room_id, 1 if request.form.get("hidden") else 0,
                      json.dumps(relay_names), device_id))
        conn.commit()
        hub.reload_device(device_id)
        kinds = {k[5:]: v for k, v in request.form.items() if k.startswith("kind_") and k[5:].isdigit()}
        if kinds:
            hub.set_relay_kinds(device_id, kinds)
        flash("Aparelho salvo.")
        return redirect(url_for("device", device_id=device_id))

    @app.post("/dispositivos/<int:device_id>/ignorar")
    @admin_required
    def ignore_device(device_id):
        device_or_404(device_id)
        conn = get_db()
        conn.execute("UPDATE devices SET ignored = 1 WHERE id = ?", (device_id,))
        conn.commit()
        hub.reload_device(device_id)
        flash("Aparelho ignorado. Ele pode ser restaurado em Dispositivos.")
        return redirect(url_for("devices"))

    @app.post("/dispositivos/<int:device_id>/restaurar")
    @admin_required
    def restore_device(device_id):
        conn = get_db()
        conn.execute("UPDATE devices SET ignored = 0 WHERE id = ?", (device_id,))
        conn.commit()
        hub.reload_device(device_id)
        flash("Aparelho restaurado.")
        return redirect(url_for("devices"))

    @app.post("/dispositivos/<int:device_id>/apagar")
    @admin_required
    def delete_device(device_id):
        conn = get_db()
        conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        conn.commit()
        hub.reload_device(device_id)
        flash("Aparelho apagado, com histórico e agendamentos. Se ele continuar enviando mensagens, volta a aparecer.")
        return redirect(url_for("devices"))

    @app.post("/dispositivos/http")
    @admin_required
    def add_http_device():
        host = request.form.get("host", "").strip().removeprefix("http://").rstrip("/")
        if not HOST.match(host):
            flash("Informe o IP ou nome do aparelho (ex.: 192.168.1.50).")
            return redirect(url_for("devices"))
        dev = hub.add_http(host, request.form.get("user", "").strip(), request.form.get("password", ""))
        flash("Aparelho adicionado." if dev["online"] else "Aparelho adicionado, mas ainda não respondeu.")
        return redirect(url_for("device", device_id=dev["id"]))

    @app.post("/dispositivos/buscar")
    @admin_required
    def discover():
        if not hub.connected:
            flash("Sem conexão com o broker MQTT.")
        else:
            hub.discover()
            flash("Busca enviada. Os aparelhos que responderem aparecem em alguns segundos.")
        return redirect(url_for("devices"))

    @app.get("/energia")
    @login_required
    def energy():
        return render_template("energy.html", page="energy")

    @app.get("/diario")
    @login_required
    def logbook_page():
        try:
            device_id = int(request.args.get("aparelho") or 0) or None
        except ValueError:
            device_id = None
        try:
            before = int(request.args.get("antes") or 0) or None
        except ValueError:
            before = None
        entries = logbook(200, device_id, before)
        names = {d["id"]: d["name"] for d in hub.list_public(include_ignored=True)}
        return render_template("logbook.html", page="logbook", entries=entries, names=names, device_id=device_id,
                               devices=hub.list_public())

    @app.get("/agendamentos")
    @login_required
    def schedules():
        return render_template("schedules.html", page="schedules", schedules=schedules_list(),
                               devices=[d for d in hub.list_public() if d["relays"] or d["light"] or d["shutters"]])

    @app.post("/agendamentos")
    @admin_required
    def create_schedule():
        data = request.form.to_dict()
        data["days"] = request.form.getlist("days")
        _id, err = save_schedule(data)
        flash(err or "Agendamento criado.")
        return redirect(url_for("schedules"))

    @app.post("/agendamentos/<int:schedule_id>/ativar")
    @admin_required
    def toggle_schedule(schedule_id):
        conn = get_db()
        conn.execute("UPDATE schedules SET enabled = 1 - enabled WHERE id = ?", (schedule_id,))
        conn.commit()
        return redirect(url_for("schedules"))

    @app.post("/agendamentos/<int:schedule_id>/apagar")
    @admin_required
    def delete_schedule(schedule_id):
        conn = get_db()
        conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        conn.commit()
        flash("Agendamento apagado.")
        return redirect(url_for("schedules"))

    # ---- configurações (cômodos e MQTT)

    @app.get("/configuracoes")
    @admin_required
    def settings():
        return render_template("settings.html", page="settings", rooms=rooms(), cfg=app.config, hub=hub,
                               counts={r["room_id"]: r["n"] for r in get_db().execute(
                                   "SELECT room_id, COUNT(*) AS n FROM devices GROUP BY room_id")})

    @app.post("/configuracoes/broker")
    @admin_required
    def save_broker():
        f = request.form
        host = (f.get("host") or "").strip()
        user = (f.get("user") or "").strip()
        port_text = (f.get("port") or "1883").strip()
        if host and not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,253}", host):
            flash("Endereço do broker inválido: use o IP ou o nome, sem http:// nem porta.")
            return redirect(url_for("settings"))
        if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            flash("Porta inválida (1 a 65535).")
            return redirect(url_for("settings"))
        password = hub.cfg["password"] if user else ""
        if user and (f.get("password") or f.get("clear_password")):
            password = "" if f.get("clear_password") else f.get("password")
        conn = get_db()
        save_broker_settings(conn, host, int(port_text), user, password)
        conn.commit()
        hub.reconfigure(host, int(port_text), user, password)
        if not host:
            flash("MQTT desligado. Só os aparelhos HTTP continuam funcionando.")
        else:
            for _ in range(30):  # espera a conexão por até 3 segundos para dar o resultado
                if hub.connected or hub.last_error:
                    break
                time.sleep(0.1)
            if hub.connected:
                flash(f"Conectado ao broker {host}:{port_text}.")
            else:
                flash(f"Broker salvo. Ainda sem conexão com {host}:{port_text}"
                      + (f" ({hub.last_error})." if hub.last_error else "; o MyHome segue tentando."))
        return redirect(url_for("settings"))

    @app.post("/configuracoes/lg")
    @admin_required
    def save_thinq():
        f = request.form
        country = (f.get("country") or "BR").strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", country):
            flash("País inválido: use a sigla de duas letras (ex.: BR).")
            return redirect(url_for("settings"))
        token = hub.thinq_cfg["token"]
        if f.get("remove"):
            token = ""
        elif (f.get("token") or "").strip():
            token = f.get("token").strip()
            if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{10,4096}", token):
                flash("Token inválido: copie o token pessoal inteiro do site da LG.")
                return redirect(url_for("settings"))
        conn = get_db()
        _set(conn, "thinq_token", token)
        _set(conn, "thinq_country", country)
        conn.commit()
        hub.thinq_configure(token, country, hub.thinq_cfg["client_id"])
        if not token:
            flash("LG ThinQ desligado. Os aparelhos LG ficam na lista até você apagá-los.")
        elif hub.thinq_sync(force_list=True):
            n = len([d for d in hub.thinq_devices() if not d["info"].get("removed")])
            flash(f"LG ThinQ conectado: {n} aparelho{'s' if n != 1 else ''} encontrado{'s' if n != 1 else ''}.")
        else:
            flash(f"Token salvo, mas a LG respondeu: {hub.thinq_error or 'erro desconhecido'}.")
        return redirect(url_for("settings"))

    def st_redirect_default() -> str:
        return request.host_url.rstrip("/") + url_for("smartthings_return")

    def st_finish(code: str, state: str | None) -> None:
        # o código colado sozinho vem pelo formulário (com CSRF); com state, ele tem que ser o deste login
        expected = session.pop("st_state", None) if state is not None else None
        if state is not None and (not expected or not hmac.compare_digest(state, expected)):
            flash("O login da Samsung não confere com o pedido deste MyHome: tente entrar de novo.")
            return
        if not code or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,1024}", code):
            flash("Código inválido: copie o endereço inteiro para onde a Samsung mandou depois do login.")
            return
        try:
            hub.st_authorize(code)
        except stc.STError as e:
            flash(f"A Samsung recusou o login: {e}.")
            return
        except Exception as e:
            flash(f"Sem resposta da Samsung ({e.__class__.__name__}).")
            return
        if hub.st_sync(force_list=True):
            n = len([d for d in hub.st_devices() if not d["info"].get("removed")])
            flash(f"SmartThings conectado: {n} aparelho{'s' if n != 1 else ''} encontrado{'s' if n != 1 else ''}.")
        else:
            flash(f"Login feito, mas o SmartThings respondeu: {hub.st_error or 'erro desconhecido'}.")

    @app.post("/configuracoes/smartthings")
    @admin_required
    def save_smartthings():
        f = request.form
        if f.get("remove"):
            hub.st_disconnect()
            flash("SmartThings desligado. Os aparelhos ficam na lista até você apagá-los.")
            return redirect(url_for("settings"))
        client_id = (f.get("client_id") or "").strip()
        secret = (f.get("client_secret") or "").strip() or hub.st_cfg["client_secret"]
        redirect_uri = (f.get("redirect_uri") or "").strip() or st_redirect_default()
        if not re.fullmatch(r"[A-Za-z0-9-]{8,100}", client_id):
            flash("Client ID inválido: copie o OAuth Client Id que o SmartThings CLI mostrou.")
            return redirect(url_for("settings"))
        if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{8,200}", secret or ""):
            flash("Client Secret inválido: copie o OAuth Client Secret que o SmartThings CLI mostrou.")
            return redirect(url_for("settings"))
        if not re.fullmatch(r"https?://[^\s<>\"']{3,500}", redirect_uri):
            flash("Endereço de retorno inválido: use um endereço http(s) completo.")
            return redirect(url_for("settings"))
        hub.st_configure(client_id, secret, redirect_uri)
        state = secrets.token_urlsafe(24)
        session["st_state"] = state
        return redirect(stc.authorize_url(client_id, redirect_uri, state))

    @app.get("/configuracoes/smartthings/retorno")
    @admin_required
    def smartthings_return():
        if request.args.get("error"):
            session.pop("st_state", None)
            flash(f"Login da Samsung cancelado ({request.args.get('error')[:60]}).")
        else:
            st_finish(request.args.get("code", ""), request.args.get("state", ""))
        return redirect(url_for("settings"))

    @app.post("/configuracoes/smartthings/codigo")
    @admin_required
    def smartthings_code():
        code, state = stc.code_from_input(request.form.get("code", ""))
        st_finish(code, state)
        return redirect(url_for("settings"))

    @app.post("/comodos")
    @admin_required
    def create_room():
        name = clean_name(request.form.get("name"))
        conn = get_db()
        if not name:
            flash("Informe o nome do cômodo.")
        elif conn.execute("SELECT 1 FROM rooms WHERE name = ?", (name,)).fetchone():
            flash("Já existe um cômodo com esse nome.")
        else:
            pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM rooms").fetchone()[0]
            conn.execute("INSERT INTO rooms (name, position) VALUES (?, ?)", (name, pos))
            conn.commit()
            hub.reload_rooms()
            flash("Cômodo criado.")
        return redirect(url_for("settings"))

    @app.post("/comodos/<int:room_id>/nome")
    @admin_required
    def rename_room(room_id):
        name = clean_name(request.form.get("name"))
        conn = get_db()
        if name and not conn.execute("SELECT 1 FROM rooms WHERE name = ? AND id <> ?", (name, room_id)).fetchone():
            conn.execute("UPDATE rooms SET name = ? WHERE id = ?", (name, room_id))
            conn.commit()
            hub.reload_rooms()
            flash("Cômodo renomeado.")
        else:
            flash("Nome vazio ou já usado.")
        return redirect(url_for("settings"))

    @app.post("/comodos/<int:room_id>/mover")
    @admin_required
    def move_room(room_id):
        ids = [r["id"] for r in rooms()]
        if room_id in ids:
            i = ids.index(room_id)
            j = i - 1 if request.form.get("dir") == "up" else i + 1
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
                conn = get_db()
                for pos, rid in enumerate(ids):
                    conn.execute("UPDATE rooms SET position = ? WHERE id = ?", (pos, rid))
                conn.commit()
                hub.reload_rooms()
        return redirect(url_for("settings"))

    @app.post("/comodos/<int:room_id>/apagar")
    @admin_required
    def delete_room(room_id):
        conn = get_db()
        conn.execute("UPDATE devices SET room_id = NULL WHERE room_id = ?", (room_id,))
        conn.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
        conn.commit()
        hub.reload_rooms()
        flash("Cômodo apagado; os aparelhos dele ficaram sem cômodo.")
        return redirect(url_for("settings"))

    # ---- conta

    @app.route("/conta", methods=["GET", "POST"])
    @login_required
    def account():
        conn = get_db()
        if request.method == "POST":
            new = request.form.get("new", "")
            if not check_password_hash(g.user["password_hash"], request.form.get("current", "")):
                flash("Senha atual incorreta.")
            elif len(new) < 8:
                flash("A nova senha precisa de pelo menos 8 caracteres.")
            elif new != request.form.get("confirm", ""):
                flash("As senhas não conferem.")
            else:
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"]))
                conn.commit()
                flash("Senha alterada.")
                return redirect(url_for("account"))
        keys = conn.execute("SELECT * FROM api_keys WHERE user_id = ? ORDER BY created_at DESC", (g.user["id"],)).fetchall()
        return render_template("account.html", page="account", keys=keys, new_key=session.pop("new_key", None))

    @app.post("/conta/nome")
    @login_required
    def set_name():
        conn = get_db()
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (clean_name(request.form.get("name")), g.user["id"]))
        conn.commit()
        flash("Nome salvo.")
        return redirect(url_for("account"))

    @app.post("/conta/chaves")
    @login_required
    def create_key():
        name = request.form.get("name", "").strip() or "App MyHome"
        session["new_key"] = {"name": name, "key": new_api_key(g.user["id"], name)}  # mostrada uma única vez
        return redirect(url_for("account"))

    @app.post("/conta/chaves/<int:key_id>/revogar")
    @login_required
    def revoke_key(key_id):
        conn = get_db()
        conn.execute("DELETE FROM api_keys WHERE id = ? AND user_id = ?", (key_id, g.user["id"]))
        conn.commit()
        flash("Chave revogada.")
        return redirect(url_for("account"))

    # ---- administração de usuários

    @app.get("/usuarios")
    @admin_required
    def users():
        rows = get_db().execute(
            """SELECT u.*, COUNT(k.id) AS keys, MAX(k.last_used_at) AS last
               FROM users u LEFT JOIN api_keys k ON k.user_id = u.id
               GROUP BY u.id ORDER BY u.username""").fetchall()
        return render_template("users.html", page="users", users=rows)

    @app.post("/usuarios")
    @admin_required
    def create_user():
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        if not USERNAME.match(username):
            flash("Usuário: 2 a 32 letras, números, ponto, hífen ou sublinhado.")
        elif len(password) < 8:
            flash("A senha precisa de pelo menos 8 caracteres.")
        elif conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            flash("Esse usuário já existe.")
        else:
            conn.execute("INSERT INTO users (username, name, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?, ?)",
                         (username, clean_name(request.form.get("name")), generate_password_hash(password),
                          1 if request.form.get("admin") else 0, _now()))
            conn.commit()
            flash(f"Usuário {username} criado.")
        return redirect(url_for("users"))

    @app.post("/usuarios/<int:user_id>/nome")
    @admin_required
    def rename_user(user_id):
        conn = get_db()
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (clean_name(request.form.get("name")), user_id))
        conn.commit()
        flash("Nome salvo.")
        return redirect(url_for("users"))

    @app.post("/usuarios/<int:user_id>/senha")
    @admin_required
    def reset_password(user_id):
        password = request.form.get("password", "")
        if len(password) < 8:
            flash("A senha precisa de pelo menos 8 caracteres.")
        else:
            conn = get_db()
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(password), user_id))
            conn.commit()
            flash("Senha redefinida.")
        return redirect(url_for("users"))

    @app.post("/usuarios/<int:user_id>/admin")
    @admin_required
    def toggle_admin(user_id):
        if user_id == g.user["id"]:
            flash("Você não pode retirar o próprio papel de administrador.")
        else:
            conn = get_db()
            conn.execute("UPDATE users SET is_admin = 1 - is_admin WHERE id = ?", (user_id,))
            conn.commit()
        return redirect(url_for("users"))

    @app.post("/usuarios/<int:user_id>/apagar")
    @admin_required
    def delete_user(user_id):
        if user_id == g.user["id"]:
            flash("Você não pode apagar a própria conta.")
        else:
            conn = get_db()
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            flash("Usuário apagado.")
        return redirect(url_for("users"))

    # ------------------------------------------------------------------ API (página e app Android)

    def user_json(u: dict) -> dict:
        return {"id": u["id"], "username": u["username"], "name": u["name"], "is_admin": bool(u["is_admin"])}

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    @app.post("/api/login")
    def api_login():
        """App: usuário e senha -> chave de API nova (guardada no aparelho)."""
        ip = request.remote_addr or "?"
        if throttled(ip):
            return jsonify(error="muitas tentativas; aguarde alguns minutos"), 429
        data = body()
        user = check_login(str(data.get("username", "")).strip(), str(data.get("password", "")))
        if not user:
            return jsonify(error="usuário ou senha inválidos"), 401
        key = new_api_key(user["id"], clean_name(data.get("device_name")) or "App MyHome")
        return jsonify(key=key, user=user_json(user), version=VERSION)

    @app.post("/api/logout")
    @api_auth()
    def api_logout():
        """App: revoga a chave usada no pedido."""
        header = request.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            conn = get_db()
            conn.execute("DELETE FROM api_keys WHERE key_hash = ?", (_hash_key(header[7:].strip()),))
            conn.commit()
        return jsonify(ok=True)

    @app.get("/api/ping")
    @api_auth()
    def api_ping():
        return jsonify(ok=True, version=VERSION, mqtt=hub.connected)

    @app.get("/api/me")
    @api_auth()
    def api_me():
        return jsonify(user_json(g.user))

    @app.get("/api/devices")
    @api_auth()
    def api_devices():
        return jsonify(devices=hub.list_public(), rooms=rooms(), mqtt=hub.connected)

    @app.get("/api/devices/<int:device_id>")
    @api_auth()
    def api_device(device_id):
        return jsonify(device_or_404(device_id))

    @app.patch("/api/devices/<int:device_id>")
    @api_auth(admin=True)
    def api_update_device(device_id):
        device_or_404(device_id)
        data = body()
        sets, args = [], []
        if "name" in data:
            sets.append("name = ?")
            args.append(clean_name(data["name"]))
        if "room_id" in data:
            rid = data["room_id"]
            if rid is not None and not any(r["id"] == rid for r in rooms()):
                return jsonify(error="cômodo não encontrado"), 400
            sets.append("room_id = ?")
            args.append(rid)
        if "hidden" in data:
            sets.append("hidden = ?")
            args.append(1 if data["hidden"] else 0)
        if isinstance(data.get("relay_names"), dict):
            sets.append("relay_names = ?")
            args.append(json.dumps({str(k): clean_name(v) for k, v in data["relay_names"].items()
                                    if str(k).isdigit() and clean_name(v)}))
        kinds = data.get("relay_types")
        if kinds is not None:
            if not isinstance(kinds, dict) or any(v not in ("light", "relay", "auto") for v in kinds.values()):
                return jsonify(error='relay_types: {"1": "light"|"relay"|"auto"}'), 400
        if sets:
            conn = get_db()
            conn.execute(f"UPDATE devices SET {', '.join(sets)} WHERE id = ?", (*args, device_id))
            conn.commit()
            hub.reload_device(device_id)
        if kinds:
            hub.set_relay_kinds(device_id, kinds)
        return jsonify(hub.get_public(device_id))

    def command_result(device_id: int, commands: list[tuple[str, str]]):
        for command, value in commands:
            if not tm.command_allowed(command, value, bool(g.user["is_admin"])):
                return jsonify(error=f"comando não permitido: {command}"), 403
        for command, value in commands:
            ok, err = hub.send(device_id, command, value, who=who())
            if not ok:
                return jsonify(error=err), 502
        return jsonify(ok=True)

    @app.post("/api/devices/<int:device_id>/power")
    @api_auth()
    def api_power(device_id):
        device_or_404(device_id)
        data = body()
        state = str(data.get("state", "TOGGLE")).upper()
        relay = data.get("relay", 1)
        if state not in ("ON", "OFF", "TOGGLE") or not isinstance(relay, int) or not 1 <= relay <= 32:
            return jsonify(error="use state ON, OFF ou TOGGLE e relay de 1 a 32"), 400
        return command_result(device_id, [(f"POWER{relay}", state)])

    @app.post("/api/devices/<int:device_id>/light")
    @api_auth()
    def api_light(device_id):
        device_or_404(device_id)
        data = body()
        cmds = []
        if "dimmer" in data:
            cmds.append(("Dimmer", str(_clamp(data["dimmer"], 0, 100))))
        if "color" in data:
            color = str(data["color"]).lstrip("#")
            if not re.fullmatch(r"[0-9A-Fa-f]{6}", color):
                return jsonify(error="cor no formato RRGGBB"), 400
            cmds.append(("Color", "#" + color.upper()))
        if "ct" in data:
            cmds.append(("CT", str(_clamp(data["ct"], 153, 500))))
        if "white" in data:
            cmds.append(("White", str(_clamp(data["white"], 0, 100))))
        if not cmds:
            return jsonify(error="informe dimmer, color, ct ou white"), 400
        return command_result(device_id, cmds)

    @app.post("/api/devices/<int:device_id>/shutter")
    @api_auth()
    def api_shutter(device_id):
        device_or_404(device_id)
        data = body()
        idx = data.get("index", 1)
        if not isinstance(idx, int) or not 1 <= idx <= 8:
            return jsonify(error="index de 1 a 8"), 400
        if "position" in data:
            return command_result(device_id, [(f"ShutterPosition{idx}", str(_clamp(data["position"], 0, 100)))])
        action = {"open": "ShutterOpen", "close": "ShutterClose", "stop": "ShutterStop"}.get(data.get("action"))
        if not action:
            return jsonify(error="informe position ou action (open, close, stop)"), 400
        return command_result(device_id, [(f"{action}{idx}", "")])

    @app.post("/api/devices/<int:device_id>/command")
    @api_auth()
    def api_command(device_id):
        """Comando Tasmota livre (console). Usuário comum: só comandos de controle."""
        device_or_404(device_id)
        data = body()
        command, value = str(data.get("command", "")).strip(), str(data.get("value", "")).strip()
        if " " in command and not value:
            command, value = command.split(" ", 1)
        return command_result(device_id, [(command, value)])

    @app.post("/api/devices/<int:device_id>/property")
    @api_auth()
    def api_property(device_id):
        """Muda uma propriedade de um aparelho LG ThinQ ou SmartThings: {"id": "<propriedade>", "value": ...}."""
        dev = device_or_404(device_id)
        data = body()
        prop = str(data.get("id", ""))
        if dev["source"] not in ("thinq", "smartthings"):
            return jsonify(error="só aparelhos LG ThinQ e SmartThings têm propriedades"), 400
        spec = hub.cloud_spec(device_id, prop)
        if spec is None:
            return jsonify(error="propriedade desconhecida"), 400
        try:
            cloud.check_value(spec, data.get("value"))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        ok, err = hub.cloud_set(device_id, prop, data.get("value"), who=who())
        if not ok:
            return jsonify(error=err), 502
        return jsonify(ok=True)

    @app.post("/api/devices/<int:device_id>/refresh")
    @api_auth()
    def api_refresh(device_id):
        dev = device_or_404(device_id)
        if dev["source"] in ("thinq", "smartthings"):
            try:
                hub.cloud_poll(device_id)
            except Exception as e:
                return jsonify(error=f"{'LG' if dev['source'] == 'thinq' else 'SmartThings'}: {e}"), 502
        elif dev["source"] == "http":
            hub.poll_http(device_id)
        else:
            with hub.lock:
                hub.status_asked.pop(dev["topic"], None)
                hub._ask_status(dev["topic"], hub.devices[device_id])
        return jsonify(ok=True)

    @app.get("/api/devices/<int:device_id>/history")
    @api_auth()
    def api_history(device_id):
        device_or_404(device_id)
        key = request.args.get("key", "")
        hours = _clamp(request.args.get("hours", 24), 1, 24 * 400)
        keys = history_keys(device_id)
        if not key:
            return jsonify(keys=keys)
        if key not in {k["key"] for k in keys}:
            return jsonify(error="medida sem histórico"), 404
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        meta = next(k for k in keys if k["key"] == key)
        return jsonify(key=key, name=meta["name"], unit=meta["unit"], step=meta["step"],
                       points=history(device_id, key, since))

    @app.get("/api/rooms")
    @api_auth()
    def api_rooms():
        return jsonify(rooms=rooms())

    @app.get("/api/energy")
    @api_auth()
    def api_energy():
        return jsonify(energy_days(_clamp(request.args.get("days", 30), 1, 366)))

    @app.get("/api/logbook")
    @api_auth()
    def api_logbook():
        device_id = request.args.get("device_id", type=int)
        before = request.args.get("before", type=int)
        return jsonify(entries=logbook(_clamp(request.args.get("limit", 100), 1, 500), device_id, before))

    @app.get("/api/schedules")
    @api_auth()
    def api_schedules():
        return jsonify(schedules=schedules_list())

    @app.post("/api/schedules")
    @api_auth(admin=True)
    def api_create_schedule():
        sid, err = save_schedule(body())
        if err:
            return jsonify(error=err), 400
        return jsonify(next(s for s in schedules_list() if s["id"] == sid)), 201

    @app.patch("/api/schedules/<int:schedule_id>")
    @api_auth(admin=True)
    def api_update_schedule(schedule_id):
        data = body()
        if "enabled" in data:
            conn = get_db()
            conn.execute("UPDATE schedules SET enabled = ? WHERE id = ?", (1 if data["enabled"] else 0, schedule_id))
            conn.commit()
        s = next((s for s in schedules_list() if s["id"] == schedule_id), None)
        return (jsonify(s), 200) if s else (jsonify(error="agendamento não encontrado"), 404)

    @app.delete("/api/schedules/<int:schedule_id>")
    @api_auth(admin=True)
    def api_delete_schedule(schedule_id):
        conn = get_db()
        conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        conn.commit()
        return jsonify(ok=True)

    @app.get("/api/events")
    @api_auth()
    def api_events():
        """Eventos ao vivo (Server-Sent Events): device, removed, log e mqtt."""
        q = hub.listen()
        is_admin = bool(g.user["is_admin"])

        def stream():
            try:
                yield f"event: hello\ndata: {json.dumps({'mqtt': hub.connected, 'version': VERSION})}\n\n"
                while True:
                    try:
                        ev = q.get(timeout=25)
                        if ev["type"] == "raw" and not is_admin:
                            continue
                        yield f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n"
                    except queue.Empty:
                        yield ": ping\n\n"
            finally:
                hub.unlisten(q)

        return Response(stream_with_context(stream()), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/icons.json")
    def icons_json():
        return jsonify(ICONS), 200, {"Cache-Control": "public, max-age=86400"}

    @app.get("/health")
    def health():
        return jsonify(status="ok", mqtt=hub.connected)

    return app


# ---------------------------------------------------------------------- ações (agendamentos)

ACTIONS = {"on": "Ligar", "off": "Desligar", "toggle": "Alternar", "dimmer": "Brilho", "color": "Cor",
           "ct": "Temperatura de cor", "shutter": "Posição da persiana"}


def action_to_command(data: dict) -> tuple[str, str]:
    """Formulário/API {"action": "on", "relay": 1, "value": ...} -> ("POWER1", "ON")."""
    action = str(data.get("action", "")).lower()
    try:
        relay = int(data.get("relay") or 1)
    except (TypeError, ValueError):
        relay = 1
    value = str(data.get("value", "")).strip()
    if action in ("on", "off", "toggle"):
        return f"POWER{relay}", action.upper()
    if action == "dimmer" and value.isdigit():
        return "Dimmer", str(_clamp(value, 0, 100))
    if action == "ct" and value.isdigit():
        return "CT", str(_clamp(value, 153, 500))
    if action == "color" and re.fullmatch(r"#?[0-9A-Fa-f]{6}", value):
        return "Color", "#" + value.lstrip("#").upper()
    if action == "shutter" and value.isdigit():
        return f"ShutterPosition{relay}", str(_clamp(value, 0, 100))
    if action == "command" and data.get("command"):
        return str(data["command"]).strip(), value
    return "", ""


def describe_action(command: str, value: str) -> str:
    m = re.match(r"^POWER(\d*)$", command, re.I)
    if m:
        verb = {"ON": "Ligar", "OFF": "Desligar", "TOGGLE": "Alternar"}.get(value.upper(), value)
        return f"{verb} (relé {m.group(1) or 1})"
    if command.lower() == "dimmer":
        return f"Brilho {value}%"
    if command.lower() == "ct":
        return f"Temperatura de cor {value}"
    if command.lower() == "color":
        return f"Cor {value}"
    if command.lower().startswith("shutterposition"):
        return f"Persiana em {value}%"
    return f"{command} {value}".strip()


def _clamp(value, lo: int, hi: int) -> int:
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        v = lo
    return max(lo, min(hi, v))


def clean_name(value) -> str:
    """Nome de exibição: uma linha, sem espaços sobrando, até 80 caracteres."""
    return " ".join(str(value or "").split())[:80]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_key(key: str) -> str:
    """As chaves são aleatórias e longas: SHA-256 basta (e permite buscar pelo hash)."""
    return hashlib.sha256(key.encode()).hexdigest()


def _secret_key(conn) -> str:
    """Chave das sessões, gerada uma vez e guardada no banco (sessões sobrevivem a reinícios)."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'secret_key'").fetchone()
    if row:
        return row["value"]
    key = secrets.token_hex(32)
    conn.execute("INSERT INTO settings (key, value) VALUES ('secret_key', ?)", (key,))
    return key


BROKER_KEYS = {"host": "mqtt_host", "port": "mqtt_port", "user": "mqtt_user", "password": "mqtt_password"}


def load_broker(conn) -> dict:
    """Broker MQTT salvo em Configurações (tabela settings). Sem endereço, o MQTT fica desligado."""
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM settings WHERE key IN (?, ?, ?, ?)", tuple(BROKER_KEYS.values()))}
    port = rows.get("mqtt_port", "1883")
    return {"host": rows.get("mqtt_host", ""), "port": int(port) if port.isdigit() else 1883,
            "user": rows.get("mqtt_user", ""), "password": rows.get("mqtt_password", "")}


THINQ_KEYS = {"token": "thinq_token", "country": "thinq_country", "client_id": "thinq_client_id"}


def _set(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def load_thinq(conn) -> dict:
    """Token pessoal da LG ThinQ, país da conta e o id do cliente (gerado uma vez e mantido)."""
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM settings WHERE key IN (?, ?, ?)", tuple(THINQ_KEYS.values()))}
    client_id = rows.get("thinq_client_id")
    if not client_id:
        client_id = f"myhome-{uuid.uuid4()}"
        _set(conn, "thinq_client_id", client_id)
        conn.commit()
    return {"token": rows.get("thinq_token", ""), "country": rows.get("thinq_country", "BR"), "client_id": client_id}


ST_KEYS = ("client_id", "client_secret", "redirect_uri", "access_token", "refresh_token", "expires_at")


def load_smartthings(conn) -> dict:
    """App OAuth do SmartThings e os tokens da conta (o hub renova e grava de novo)."""
    keys = tuple(f"st_{k}" for k in ST_KEYS)
    rows = {r["key"]: r["value"] for r in conn.execute(
        f"SELECT key, value FROM settings WHERE key IN ({', '.join('?' * len(keys))})", keys)}
    cfg = {k: rows.get(f"st_{k}", "") for k in ST_KEYS}
    try:
        cfg["expires_at"] = int(float(cfg["expires_at"] or 0))
    except ValueError:
        cfg["expires_at"] = 0
    return cfg


def save_broker_settings(conn, host: str, port: int, user: str, password: str) -> None:
    values = {"host": host, "port": str(port), "user": user, "password": password}
    for k, key in BROKER_KEYS.items():
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, values[k]))


def _ensure_admin(app: Flask, conn) -> None:
    """Cria o administrador na primeira execução. Sem MYHOME_PASSWORD, gera uma senha e mostra no log."""
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return
    password = app.config["INITIAL_PASSWORD"]
    if not password:
        password = secrets.token_urlsafe(12)
        print(f"[MyHome] Usuário criado: {app.config['INITIAL_USER']} / senha: {password}", flush=True)
    conn.execute("INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
                 (app.config["INITIAL_USER"], generate_password_hash(password), _now()))
