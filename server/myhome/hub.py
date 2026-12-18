"""Hub do MyHome: conexão MQTT, estado dos aparelhos Tasmota, histórico, diário e eventos ao vivo.

Tudo que chega do broker passa por Hub.handle(topic, payload). Os aparelhos ficam em memória
(self.devices) e no banco (tabela devices); cada mudança é enviada às páginas e apps abertos
(Hub.listen) como evento JSON.
"""
import json
import queue
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from . import db
from . import tasmota as tm

ONLINE_PAYLOADS = ("online",)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Hub:
    def __init__(self, db_path: str, mqtt: dict | None = None, history_days: int = 365,
                 publish=None, http_get=None):
        """mqtt: {"host", "port", "user", "password", "client_id", "discovery_prefix", "group_topic"}.

        publish(topic, payload) e http_get(url) substituem o MQTT e o HTTP reais (testes).
        """
        self.db_path = db_path
        self.cfg = {"host": "", "port": 1883, "user": "", "password": "", "client_id": "myhome",
                    "discovery_prefix": "tasmota/discovery", "group_topic": "tasmotas", **(mqtt or {})}
        self.history_days = history_days
        self.lock = threading.RLock()
        self.conn = db.connect(db_path)
        self.devices: dict[int, dict] = {}
        self.by_topic: dict[str, int] = {}
        self.custom_prefixes: dict[str, tuple[str, str]] = {}  # "casa/sala/stat/" -> ("sala", "stat")
        self.rooms: dict[int, dict] = {}
        self.listeners: set[queue.Queue] = set()
        self.pending: dict[int, tuple[str, float]] = {}  # quem mandou o último comando (para o diário)
        self.status_asked: dict[str, float] = {}
        self._publish = publish
        self._http_get = http_get or _http_get
        self.client = None
        self.connected = publish is not None
        self.last_error = ""
        self._stop = threading.Event()
        self.load()

    # ------------------------------------------------------------------ carga e gravação

    def load(self) -> None:
        with self.lock:
            self.devices.clear()
            self.by_topic.clear()
            for row in self.conn.execute("SELECT * FROM devices"):
                dev = dict(row)
                for k in ("info", "relay_names", "state"):
                    dev[k] = json.loads(dev[k] or "{}")
                dev["online"] = bool(dev["online"])
                self.devices[dev["id"]] = dev
                self.by_topic[dev["topic"]] = dev["id"]
                self._register_prefixes(dev)
            self.reload_rooms()

    def reload_rooms(self) -> None:
        with self.lock:
            self.rooms = {r["id"]: dict(r) for r in self.conn.execute("SELECT * FROM rooms ORDER BY position, name")}
            for dev in self.devices.values():
                if dev["room_id"] not in self.rooms:
                    dev["room_id"] = None

    def reload_device(self, device_id: int) -> None:
        """Recarrega do banco os campos editados na página (nome, cômodo, relés, oculto, ignorado)."""
        with self.lock:
            row = self.conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
            if not row:
                dev = self.devices.pop(device_id, None)
                if dev:
                    self.by_topic.pop(dev["topic"], None)
                    self._emit({"type": "removed", "id": device_id})
                return
            dev = self.devices.get(device_id)
            if dev is None:
                self.load()
                dev = self.devices[device_id]
            for k in ("name", "room_id", "hidden", "ignored", "http_host", "http_user", "http_password"):
                dev[k] = row[k]
            dev["relay_names"] = json.loads(row["relay_names"] or "{}")
            self._emit_device(dev)

    def _save(self, dev: dict) -> None:
        self.conn.execute(
            "UPDATE devices SET info = ?, state = ?, online = ?, last_seen = ? WHERE id = ?",
            (json.dumps(dev["info"]), json.dumps(dev["state"]), int(dev["online"]), dev["last_seen"], dev["id"]))
        self.conn.commit()

    def _create(self, topic: str, source: str = "mqtt", **extra) -> dict:
        cur = self.conn.execute(
            "INSERT INTO devices (topic, source, http_host, http_user, http_password, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (topic, source, extra.get("http_host", ""), extra.get("http_user", ""), extra.get("http_password", ""),
             now_iso()))
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM devices WHERE id = ?", (cur.lastrowid,)).fetchone()
        dev = dict(row)
        dev.update(info={}, relay_names={}, state={}, online=False)
        self.devices[dev["id"]] = dev
        self.by_topic[topic] = dev["id"]
        return dev

    def _device(self, topic: str, create: bool) -> dict | None:
        dev_id = self.by_topic.get(topic)
        if dev_id is not None:
            return self.devices.get(dev_id)
        if not create or not topic:
            return None
        dev = self._create(topic)
        self.log(dev["id"], "Novo aparelho encontrado")
        return dev

    def _register_prefixes(self, dev: dict) -> None:
        ft = dev["info"].get("fulltopic") or tm.DEFAULT_FULLTOPIC
        if ft == tm.DEFAULT_FULLTOPIC or dev["source"] != "mqtt":
            return
        prefixes = dev["info"].get("prefixes") or tm.DEFAULT_PREFIXES
        for p in prefixes[1:3]:
            pattern = tm.topic_pattern(ft, dev["topic"], p)
            if pattern not in self.custom_prefixes:
                self.custom_prefixes[pattern] = (dev["topic"], p)
                if self.client is not None and self.connected:
                    self.client.subscribe(pattern + "#")

    # ------------------------------------------------------------------ eventos ao vivo

    def listen(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self.lock:
            self.listeners.add(q)
        return q

    def unlisten(self, q: queue.Queue) -> None:
        with self.lock:
            self.listeners.discard(q)

    def _emit(self, event: dict) -> None:
        for q in list(self.listeners):
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def _raw(self, device_id: int, topic: str, payload) -> None:
        """Resposta bruta de um aparelho (console da página do aparelho; só administradores recebem)."""
        text = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else str(payload)
        self._emit({"type": "raw", "device_id": device_id, "topic": topic, "payload": text[:4000]})

    def _emit_device(self, dev: dict) -> None:
        self._emit({"type": "device", "device": self.public(dev)})

    # ------------------------------------------------------------------ diário e histórico

    def log(self, device_id: int | None, text: str, user_id: int | None = None) -> None:
        at = now_iso()
        self.conn.execute("INSERT INTO logbook (at, device_id, user_id, text) VALUES (?, ?, ?, ?)",
                          (at, device_id, user_id, text))
        self.conn.commit()
        self._emit({"type": "log", "at": at, "device_id": device_id, "text": text})

    def _history(self, dev: dict, values: dict[str, float], at: str | None = None) -> None:
        if not values:
            return
        at = at or now_iso()
        self.conn.executemany("INSERT INTO history (device_id, at, key, value) VALUES (?, ?, ?, ?)",
                              [(dev["id"], at, k, v) for k, v in values.items()])

    def prune(self) -> None:
        """Apaga histórico e diário mais antigos que history_days."""
        limit = (datetime.now(timezone.utc) - timedelta(days=self.history_days)).isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute("DELETE FROM history WHERE at < ?", (limit,))
            self.conn.execute("DELETE FROM logbook WHERE at < ?", (limit,))
            self.conn.commit()

    # ------------------------------------------------------------------ mensagens MQTT

    def handle(self, topic: str, payload: bytes | str) -> None:
        with self.lock:
            try:
                self._handle(topic, payload)
            except Exception as e:  # uma mensagem estranha não pode derrubar a conexão
                print(f"[MyHome] erro ao tratar {topic}: {e!r}", flush=True)

    def _handle(self, topic: str, payload) -> None:
        disc = self.cfg["discovery_prefix"].rstrip("/") + "/"
        if topic.startswith(disc):
            self._discovery(topic[len(disc):], tm.parse_json(payload))
            return
        route = self._route(topic)
        if not route:
            return
        dev_topic, prefix, suffix = route
        data = tm.parse_json(payload)
        if prefix == "stat" and dev_topic in self.by_topic and (suffix == "RESULT" or suffix.startswith("STATUS")):
            self._raw(self.by_topic[dev_topic], f"{prefix}/{dev_topic}/{suffix}", payload)
        creates = suffix in ("LWT", "STATE") or suffix.startswith("STATUS")
        dev = self._device(dev_topic, create=creates and not (suffix == "LWT" and not _is_online(dev_topic, data, None)))
        if dev is None:
            # Aparelho desconhecido falando: pergunta quem é (a resposta cria o aparelho).
            if prefix in ("stat", "tele"):
                self._ask_status(dev_topic)
            return
        if dev["ignored"]:
            return
        changed = False
        if suffix == "LWT":
            changed = self._set_online(dev, _is_online(dev_topic, data, dev))
            if dev["online"] and not dev["info"].get("firmware"):
                self._ask_status(dev_topic, dev)
        else:
            changed = self._set_online(dev, True)
            if suffix in ("STATE", "RESULT") and isinstance(data, dict):
                changed |= self._apply_state(dev, data)
            elif suffix == "SENSOR" and isinstance(data, dict):
                changed |= self._apply_sensors(dev, data, record=True)
            elif suffix.startswith("POWER") and isinstance(data, str):
                idx = suffix[5:]
                if idx == "" or idx.isdigit():
                    changed |= self._apply_state(dev, {suffix: data})
            elif suffix.startswith("STATUS") and isinstance(data, dict):
                changed |= self._apply_status(dev, data)
            elif suffix == "INFO2" and isinstance(data, dict):
                ip = (data.get("Info2") or data).get("IPAddress")
                if ip and dev["info"].get("ip") != ip:
                    dev["info"]["ip"] = ip
                    changed = True
            if not dev["info"].get("firmware") and suffix in ("STATE", "SENSOR"):
                self._ask_status(dev_topic, dev)
        dev["last_seen"] = now_iso()
        self._save(dev)
        if changed:
            self._emit_device(dev)

    def _route(self, topic: str) -> tuple[str, str, str] | None:
        for pattern, (dev_topic, prefix) in self.custom_prefixes.items():
            if topic.startswith(pattern):
                return dev_topic, prefix, topic[len(pattern):]
        parts = tm.split_topic(topic)
        return (parts[1], parts[0], parts[2]) if parts else None

    def _discovery(self, rest: str, data) -> None:
        parts = rest.split("/")
        if len(parts) < 2 or not isinstance(data, dict):
            return
        mac, kind = tm.normalize_mac(parts[0]), parts[-1]
        if kind == "config":
            info = tm.parse_discovery(data)
            if not info["topic"]:
                return
            dev = self._device(info["topic"], create=True)
            if dev["ignored"]:
                return
            relays = info.pop("relays")
            dev["info"].update({k: v for k, v in info.items() if v not in ("", None)})
            dev["info"]["relays"] = relays
            dev["info"]["discovery"] = True
            dev["info"]["light"] = info["light"]
            dev["info"]["friendly_names"] = data.get("fn") or []
            self._register_prefixes(dev)
            dev["last_seen"] = now_iso()
            self._save(dev)
            self._emit_device(dev)
        elif kind == "sensors":
            dev = next((d for d in self.devices.values() if d["info"].get("mac") == mac), None)
            sn = data.get("sn")
            if dev and not dev["ignored"] and isinstance(sn, dict):
                self._apply_sensors(dev, sn, record=False)
                self._save(dev)
                self._emit_device(dev)

    def _set_online(self, dev: dict, online: bool) -> bool:
        if dev["online"] == online:
            return False
        dev["online"] = online
        self.log(dev["id"], f"{self.display_name(dev)} ficou {'online' if online else 'offline'}")
        return True

    def _apply_state(self, dev: dict, data: dict) -> bool:
        st = dev["state"]
        changed = False
        powers = tm.power_states(data)
        if powers:
            power = st.setdefault("power", {})
            for idx, value in powers.items():
                old = power.get(str(idx))
                if old != value:
                    power[str(idx)] = value
                    changed = True
                    if value in ("ON", "OFF"):
                        self._history(dev, {f"POWER{idx}": 1.0 if value == "ON" else 0.0})
                        if old is not None:
                            who = self._who(dev["id"])
                            verb = "ligou" if value == "ON" else "desligou"
                            self.log(dev["id"], f"{self.relay_name(dev, idx)} {verb}{who}")
            self.conn.commit()
            if not dev["info"].get("discovery"):
                known = {r["index"] for r in dev["info"].get("relays", [])}
                for idx in sorted(powers):
                    if idx not in known:
                        dev["info"].setdefault("relays", []).append({"index": idx, "type": "relay", "name": ""})
                dev["info"]["relays"].sort(key=lambda r: r["index"])
        light = tm.light_state(data)
        if light:
            old = st.get("light", {})
            if any(old.get(k) != v for k, v in light.items()):
                st["light"] = {**old, **light}
                changed = True
            if not dev["info"].get("discovery"):
                caps = ["dimmer"] if "dimmer" in light else []
                if "HSBColor" in data:
                    caps.append("color")
                if "ct" in light:
                    caps.append("ct")
                if set(caps) - set(dev["info"].get("light", [])):
                    dev["info"]["light"] = sorted(set(caps) | set(dev["info"].get("light", [])),
                                                  key=["dimmer", "color", "white", "ct"].index)
                    relays = dev["info"].get("relays") or []
                    if relays and all(r["type"] != "light" for r in relays):
                        relays[0]["type"] = "light"
                    changed = True
        wifi = data.get("Wifi")
        if isinstance(wifi, dict):
            new = {"rssi": wifi.get("RSSI"), "signal": wifi.get("Signal"), "ssid": wifi.get("SSId", "")}
            if st.get("wifi") != new:
                st["wifi"] = new
                changed = True
        if isinstance(data.get("Uptime"), str):
            st["uptime"] = data["Uptime"]
        for k in ("Fade", "Speed", "Scheme"):
            if isinstance(data.get(k), (int, float, str)):
                st.setdefault("light", {})[k.lower()] = data[k]
        return changed

    def _apply_sensors(self, dev: dict, data: dict, record: bool) -> bool:
        st = dev["state"]
        sensors = st.setdefault("sensors", {})
        for k, v in data.items():
            if isinstance(v, dict) and isinstance(sensors.get(k), dict):
                sensors[k] = {**sensors[k], **v}
            else:
                sensors[k] = v
        values = tm.flatten_sensors(data)
        if record:
            self._history(dev, values)
            self.conn.commit()
        st["values"] = tm.flatten_sensors(sensors)
        # Persianas (Shutter1: {"Position": 50, ...})
        shutters = {k: v for k, v in sensors.items() if k.startswith("Shutter") and isinstance(v, dict)}
        if shutters:
            st["shutters"] = {k[7:] or "1": v.get("Position") for k, v in shutters.items()}
        return bool(values) or bool(data)

    def _apply_status(self, dev: dict, data: dict) -> bool:
        merged = tm.merge_status(data)
        changed = False
        for k in ("device_name", "firmware", "ip", "hostname", "mac", "friendly_names"):
            if k in merged and dev["info"].get(k) != merged[k]:
                dev["info"][k] = merged[k]
                changed = True
        if "state" in merged:
            changed |= self._apply_state(dev, merged["state"])
        if "sensors" in merged:
            changed |= self._apply_sensors(dev, merged["sensors"], record=False)
        return changed

    def _who(self, device_id: int) -> str:
        who, when = self.pending.get(device_id, ("", 0))
        return f" (por {who})" if who and time.time() - when < 15 else ""

    def _ask_status(self, topic: str, dev: dict | None = None) -> None:
        """Pede "Status 0" a um aparelho (no máximo uma vez a cada 10 minutos)."""
        if time.time() - self.status_asked.get(topic, 0) < 600:
            return
        self.status_asked[topic] = time.time()
        info = dev["info"] if dev else {}
        prefix = (info.get("prefixes") or tm.DEFAULT_PREFIXES)[0]
        self._mqtt_publish(tm.topic_pattern(info.get("fulltopic"), topic, prefix) + "STATUS", "0")

    # ------------------------------------------------------------------ nomes e JSON público

    def display_name(self, dev: dict) -> str:
        info = dev["info"]
        names = info.get("friendly_names") or []
        return dev["name"] or info.get("device_name") or (names[0] if names else "") or dev["topic"]

    def relay_name(self, dev: dict, idx: int) -> str:
        custom = dev["relay_names"].get(str(idx))
        if custom:
            return custom
        relays = dev["info"].get("relays") or []
        if len(relays) <= 1:
            return self.display_name(dev)
        names = dev["info"].get("friendly_names") or []
        if idx - 1 < len(names) and names[idx - 1] and names[idx - 1] != dev["info"].get("device_name"):
            return names[idx - 1]
        return f"{self.display_name(dev)} {idx}"

    def public(self, dev: dict) -> dict:
        info, st = dev["info"], dev["state"]
        power = st.get("power", {})
        relays = [{"index": r["index"], "type": r["type"], "name": self.relay_name(dev, r["index"]),
                   "state": power.get(str(r["index"]))} for r in info.get("relays", [])]
        values = st.get("values", {})
        sensors = []
        for key in sorted(values, key=tm.sensor_order):
            name, unit = tm.sensor_label(key)
            sensors.append({"key": key, "name": name, "unit": unit, "value": values[key],
                            "icon": tm.sensor_icon(key), "source": key.split(".")[0] if "." in key else ""})
        energy = None
        if "ENERGY.Power" in values or "ENERGY.Total" in values:
            energy = {k.lower(): values.get(f"ENERGY.{k}") for k in
                      ("Power", "Today", "Yesterday", "Total", "Voltage", "Current", "Factor")}
        light_caps = info.get("light") or []
        light = None
        if light_caps:
            light_relay = next((r["index"] for r in relays if r["type"] == "light"), relays[0]["index"] if relays else 1)
            light = {"caps": light_caps, "relay": light_relay, **st.get("light", {})}
        kind = ("light" if light else "shutter" if info.get("shutter") or st.get("shutters")
                else "switch" if relays else "sensor")
        room = self.rooms.get(dev["room_id"]) if dev["room_id"] else None
        ip = info.get("ip") or (dev["http_host"] if dev["source"] == "http" else "")
        return {
            "id": dev["id"],
            "topic": dev["topic"],
            "name": self.display_name(dev),
            "kind": kind,
            "room_id": dev["room_id"],
            "room": room["name"] if room else "",
            "hidden": bool(dev["hidden"]),
            "online": dev["online"],
            "last_seen": dev["last_seen"],
            "source": dev["source"],
            "ip": ip,
            "mac": info.get("mac", ""),
            "model": info.get("model", ""),
            "firmware": info.get("firmware", ""),
            "hostname": info.get("hostname", ""),
            "web_url": f"http://{ip}/" if ip else "",
            "relays": relays,
            "light": light,
            "shutters": st.get("shutters") or {},
            "sensors": sensors,
            "energy": energy,
            "wifi": st.get("wifi"),
            "uptime": st.get("uptime", ""),
        }

    def list_public(self, include_ignored: bool = False) -> list[dict]:
        with self.lock:
            devs = [d for d in self.devices.values() if include_ignored or not d["ignored"]]
            return sorted((self.public(d) for d in devs), key=lambda d: d["name"].lower())

    def get_public(self, device_id: int) -> dict | None:
        with self.lock:
            dev = self.devices.get(device_id)
            return self.public(dev) if dev and not dev["ignored"] else None

    # ------------------------------------------------------------------ comandos

    def send(self, device_id: int, command: str, value: str = "", who: str = "") -> tuple[bool, str]:
        """Envia um comando Tasmota (ex.: POWER1 ON). Devolve (ok, mensagem de erro)."""
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["ignored"]:
                return False, "aparelho não encontrado"
            if who:
                self.pending[device_id] = (who, time.time())
            if dev["source"] == "http":
                host, user, pw = dev["http_host"], dev["http_user"], dev["http_password"]
            else:
                info = dev["info"]
                prefix = (info.get("prefixes") or tm.DEFAULT_PREFIXES)[0]
                topic = tm.topic_pattern(info.get("fulltopic"), dev["topic"], prefix) + command
                if not self.connected:
                    return False, "sem conexão com o broker MQTT"
                self._mqtt_publish(topic, value)
                return True, ""
        # HTTP fora do lock (pode demorar até o timeout)
        try:
            data = self._http_command(host, user, pw, f"{command} {value}".strip())
        except Exception as e:
            self.http_result(device_id, None)
            return False, f"o aparelho não respondeu ({e.__class__.__name__})"
        self._raw(device_id, f"http://{host}/cm", json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else str(data))
        self.http_result(device_id, {"state": data} if isinstance(data, dict) else None)
        return True, ""

    def _mqtt_publish(self, topic: str, payload: str) -> None:
        if self._publish is not None:
            self._publish(topic, payload)
        elif self.client is not None and self.connected:
            self.client.publish(topic, payload)

    def discover(self) -> None:
        """Pede "Status 0" a todos os Tasmota (tópico de grupo) e a cada aparelho com FullTopic próprio."""
        self._mqtt_publish(f"cmnd/{self.cfg['group_topic']}/STATUS", "0")
        with self.lock:
            for dev in self.devices.values():
                if dev["source"] == "mqtt" and dev["info"].get("fulltopic", tm.DEFAULT_FULLTOPIC) != tm.DEFAULT_FULLTOPIC:
                    self.status_asked.pop(dev["topic"], None)
                    self._ask_status(dev["topic"], dev)

    # ------------------------------------------------------------------ aparelhos só por HTTP

    def add_http(self, host: str, user: str = "", password: str = "") -> dict:
        with self.lock:
            topic = f"http-{host}"
            if topic in self.by_topic:
                return self.devices[self.by_topic[topic]]
            dev = self._create(topic, "http", http_host=host, http_user=user, http_password=password)
            self.log(dev["id"], f"Aparelho HTTP {host} adicionado")
        self.poll_http(dev["id"])
        return dev

    def _http_command(self, host: str, user: str, pw: str, cmnd: str):
        query = {"cmnd": cmnd}
        if user or pw:
            query.update(user=user or "admin", password=pw)
        body = self._http_get(f"http://{host}/cm?{urllib.parse.urlencode(query)}")
        return tm.parse_json(body)

    def poll_http(self, device_id: int) -> None:
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["source"] != "http" or dev["ignored"]:
                return
            host, user, pw = dev["http_host"], dev["http_user"], dev["http_password"]
        try:
            data = self._http_command(host, user, pw, "Status 0")
        except Exception:
            data = None
        self.http_result(device_id, {"status": data} if isinstance(data, dict) else None)

    def http_result(self, device_id: int, result: dict | None) -> None:
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev:
                return
            changed = self._set_online(dev, result is not None)
            if result and "status" in result:
                data = result["status"]
                changed |= self._apply_status(dev, data)
                sns = data.get("StatusSNS")
                last = dev["state"].get("history_at", "")
                if isinstance(sns, dict) and last < (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat():
                    self._history(dev, tm.flatten_sensors(sns))
                    dev["state"]["history_at"] = now_iso()
                    self.conn.commit()
            elif result and "state" in result:
                changed |= self._apply_state(dev, result["state"])
            if result is not None:
                dev["last_seen"] = now_iso()
            self._save(dev)
            if changed:
                self._emit_device(dev)

    # ------------------------------------------------------------------ execução

    def start(self) -> None:
        """Conecta ao broker (se configurado) e inicia as tarefas periódicas."""
        if self.cfg["host"] and self._publish is None:
            self._start_mqtt()
        threading.Thread(target=self._http_loop, name="myhome-http", daemon=True).start()
        threading.Thread(target=self._maintenance_loop, name="myhome-maint", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._stop_mqtt()

    def _stop_mqtt(self) -> None:
        client, self.client = self.client, None
        if client is not None:
            client.disconnect()
            client.loop_stop()

    def reconfigure(self, host: str, port: int, user: str, password: str) -> None:
        """Troca o broker (Configurações): desconecta do atual e conecta ao novo, sem reiniciar o servidor."""
        self.cfg.update(host=host, port=int(port), user=user, password=password)
        if self._publish is not None:  # testes: MQTT simulado
            return
        self._stop_mqtt()
        was = self.connected
        self.connected = False
        self.last_error = ""
        if was:
            self._emit({"type": "mqtt", "connected": False})
        if host and not self._stop.is_set():
            self._start_mqtt()

    def _start_mqtt(self) -> None:
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.cfg["client_id"])
        if self.cfg["user"]:
            client.username_pw_set(self.cfg["user"], self.cfg["password"] or None)
        client.reconnect_delay_set(1, 60)

        def on_connect(c, _userdata, _flags, reason, _props=None):
            if c is not self.client:  # cliente antigo (o broker foi trocado)
                return
            if reason.is_failure:
                self.last_error = str(reason)
                print(f"[MyHome] MQTT recusou a conexão: {reason}", flush=True)
                return
            self.connected = True
            self.last_error = ""
            print(f"[MyHome] MQTT conectado a {self.cfg['host']}:{self.cfg['port']}", flush=True)
            subs = [f"{self.cfg['discovery_prefix'].rstrip('/')}/#", "tele/#", "stat/#"]
            subs += [p + "#" for p in self.custom_prefixes]
            for s in subs:
                c.subscribe(s)
            self._emit({"type": "mqtt", "connected": True})
            self.discover()

        def on_disconnect(c, _userdata, _flags, reason, _props=None):
            if c is not self.client:
                return
            self.connected = False
            self.last_error = str(reason)
            print(f"[MyHome] MQTT desconectado: {reason}", flush=True)
            self._emit({"type": "mqtt", "connected": False})

        def on_connect_fail(c, _userdata):
            if c is self.client:
                self.last_error = "sem resposta do broker"

        def on_message(c, _userdata, msg):
            if c is self.client:
                self.handle(msg.topic, msg.payload)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.on_connect_fail = on_connect_fail
        self.client = client
        try:
            client.connect_async(self.cfg["host"], int(self.cfg["port"]), keepalive=60)
        except (OSError, ValueError) as e:
            self.last_error = str(e)
        client.loop_start()

    def _http_loop(self) -> None:
        while not self._stop.wait(30):
            with self.lock:
                ids = [d["id"] for d in self.devices.values() if d["source"] == "http" and not d["ignored"]]
            for dev_id in ids:
                self.poll_http(dev_id)

    def _maintenance_loop(self) -> None:
        while True:
            try:
                self.prune()
            except Exception as e:
                print(f"[MyHome] limpeza do histórico falhou: {e!r}", flush=True)
            if self._stop.wait(3600):
                return


def _is_online(topic: str, data, dev: dict | None) -> bool:
    text = data if isinstance(data, str) else ""
    online = (dev["info"].get("online_text") if dev else None) or "Online"
    return text.strip().lower() == online.lower()


def _http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.read()
