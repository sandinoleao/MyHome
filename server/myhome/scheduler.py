"""Agendamentos: comandos enviados num horário, nos dias da semana escolhidos (fuso do servidor)."""
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from . import db

DAY_NAMES = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


def due(schedules, now: datetime) -> list:
    """Agendamentos que vencem agora (mesmo HH:MM e dia da semana) e ainda não rodaram neste minuto."""
    stamp = now.strftime("%Y-%m-%d %H:%M")
    hhmm = now.strftime("%H:%M")
    wd = str(now.weekday())
    return [s for s in schedules
            if s["enabled"] and s["time"] == hhmm and wd in s["days"] and (s["last_run"] or "") != stamp]


def run_due(hub, db_path: str, now: datetime) -> list[int]:
    """Executa os agendamentos vencidos; devolve os ids executados."""
    conn = db.connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM schedules").fetchall()
        done = []
        stamp = now.strftime("%Y-%m-%d %H:%M")
        for s in due(rows, now):
            conn.execute("UPDATE schedules SET last_run = ? WHERE id = ?", (stamp, s["id"]))
            conn.commit()
            ok, err = hub.send(s["device_id"], s["command"], s["value"], who=f"agendamento “{s['name'] or s['id']}”")
            if not ok:
                with hub.lock:
                    hub.log(s["device_id"], f"Agendamento “{s['name'] or s['id']}” falhou: {err}")
            done.append(s["id"])
        return done
    finally:
        conn.close()


def start(hub, db_path: str, tz: ZoneInfo) -> threading.Thread:
    def loop():
        while not hub._stop.wait(15):
            try:
                run_due(hub, db_path, datetime.now(tz))
            except Exception as e:
                print(f"[MyHome] agendamentos: {e!r}", flush=True)

    t = threading.Thread(target=loop, name="myhome-scheduler", daemon=True)
    t.start()
    return t


def describe_days(days: str) -> str:
    if days == "0123456":
        return "Todos os dias"
    if days == "01234":
        return "Dias úteis"
    if days == "56":
        return "Fins de semana"
    return ", ".join(DAY_NAMES[int(d)] for d in days if d.isdigit() and int(d) < 7)
