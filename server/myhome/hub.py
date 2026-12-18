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
from . import cloud
from . import smartthings as stc
from . import thinq as lg

ONLINE_PAYLOADS = ("online",)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Hub:
    def __init__(self, db_path: str, mqtt: dict | None = None, history_days: int = 365,
                 publish=None, http_get=None, thinq: dict | None = None, thinq_http=None,
                 smartthings: dict | None = None, st_http=None):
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
        # LG ThinQ: {"token", "country", "client_id"}; thinq_http substitui a rede nos testes
        self.thinq_cfg = {"token": "", "country": "BR", "client_id": "", **(thinq or {})}
        self._thinq_http = thinq_http
        self.thinq_error = ""
        self.thinq_synced = ""
        self._thinq_wake = threading.Event()
        self._thinq_list_at = 0.0
        self._thinq_backoff_until = 0.0
        # SmartThings: app OAuth e tokens (ver st_api); st_http substitui a rede nos testes
        self.st_cfg = {"client_id": "", "client_secret": "", "redirect_uri": "", "access_token": "",
                       "refresh_token": "", "expires_at": 0, **(smartthings or {})}
        self._st_http = st_http
        self.st_error = ""
        self.st_synced = ""
        self._st_wake = threading.Event()
        self._st_token_lock = threading.Lock()
        self._st_list_at = 0.0
        self._st_backoff_until = 0.0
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

    RELAY_KINDS = ("light", "relay")

    @staticmethod
    def relay_type(dev: dict, relay: dict) -> str:
        """Tipo do relé: o escolhido pelo administrador (luz ou tomada/interruptor) ou o detectado."""
        chosen = (dev["info"].get("relay_kinds") or {}).get(str(relay["index"]))
        if chosen in Hub.RELAY_KINDS and relay["type"] in Hub.RELAY_KINDS:
            return chosen
        return relay["type"]

    def set_relay_kinds(self, device_id: int, kinds: dict) -> None:
        """{"1": "light"|"relay"|"auto"}: auto (ou ausente) volta ao tipo detectado."""
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["source"] not in ("mqtt", "http"):
                return
            current = dict(dev["info"].get("relay_kinds") or {})
            for k, v in kinds.items():
                k = str(k)
                if not k.isdigit():
                    continue
                if v in self.RELAY_KINDS:
                    current[k] = v
                else:
                    current.pop(k, None)
            dev["info"]["relay_kinds"] = current
            self._save(dev)
            self._emit_device(dev)

    def public(self, dev: dict) -> dict:
        if dev["source"] in CLOUD:
            return self._cloud_public(dev)
        info, st = dev["info"], dev["state"]
        power = st.get("power", {})
        relays = [{"index": r["index"], "type": self.relay_type(dev, r), "name": self.relay_name(dev, r["index"]),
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
        plain = [r for r in relays if r["type"] != "shutter"]
        kind = ("light" if light or (plain and all(r["type"] == "light" for r in plain))
                else "shutter" if info.get("shutter") or st.get("shutters")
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
            if dev["source"] in CLOUD:  # marca quem mandou só se o comando chegar à nuvem
                return self._cloud_power_command(dev, command, value, who)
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
        threading.Thread(target=self._thinq_loop, name="myhome-thinq", daemon=True).start()
        if self.thinq_cfg["token"]:
            self._thinq_wake.set()
        threading.Thread(target=self._st_loop, name="myhome-smartthings", daemon=True).start()
        if self.st_ready():
            self._st_wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._thinq_wake.set()
        self._st_wake.set()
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


    # ------------------------------------------------------------------ aparelhos de nuvem (LG ThinQ e SmartThings)

    CLOUD_AFTER_CONTROL = 3  # segundos para reler o estado depois de um comando

    def cloud_devices(self, source: str) -> list[dict]:
        with self.lock:
            return [d for d in self.devices.values() if d["source"] == source]

    def _cloud_load(self, source: str, topic: str, found_text: str, info: dict, specs: list[dict],
                    relay_type: str = "relay") -> int:
        """Cria ou atualiza o aparelho de nuvem com o tópico interno topic. Devolve o id."""
        mod = CLOUD[source]["mod"]
        with self.lock:
            dev = self.devices.get(self.by_topic.get(topic, -1))
            if dev is None:
                dev = self._create(topic, source)
                self.log(dev["id"], found_text)
            dev["info"].update(info, removed=False)
            if specs or "specs" not in dev["info"]:
                dev["info"]["specs"] = specs
            power = mod.power_spec(dev["info"]["specs"])
            dev["info"]["relays"] = [{"index": 1, "type": relay_type, "name": ""}] if power else []
            self._save(dev)
            self._emit_device(dev)
            return dev["id"]

    def _cloud_mark_removed(self, source: str, id_key: str, seen: set) -> None:
        """Aparelhos que saíram da conta ficam offline (o administrador pode apagar)."""
        with self.lock:
            for dev in self.cloud_devices(source):
                if dev["info"].get(id_key) not in seen and not dev["info"].get("removed"):
                    dev["info"]["removed"] = True
                    self._set_online(dev, False)
                    self._save(dev)
                    self._emit_device(dev)

    def _cloud_offline(self, device_id: int) -> None:
        with self.lock:
            dev = self.devices.get(device_id)
            if dev and self._set_online(dev, False):
                self._save(dev)
                self._emit_device(dev)

    def _cloud_apply(self, device_id: int, values: dict) -> None:
        """Grava os valores lidos da nuvem: liga/desliga, diário e histórico."""
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["source"] not in CLOUD:
                return
            c = CLOUD[dev["source"]]
            mod = c["mod"]
            specs = dev["info"].get("specs") or []
            st = dev["state"]
            old = st.get(c["key"]) or {}
            changed = self._set_online(dev, True)
            by_id = {s["id"]: s for s in specs}
            history = {}
            power = mod.power_spec(specs)
            first = not old
            for pid, value in values.items():
                if old.get(pid) == value:
                    continue
                changed = True
                spec = by_id.get(pid)
                if spec is None:
                    continue
                if power and pid == power["id"] and value in (mod.POWER_ON, mod.POWER_OFF):
                    on = value == mod.POWER_ON
                    st.setdefault("power", {})["1"] = "ON" if on else "OFF"
                    history["POWER1"] = 1.0 if on else 0.0
                    if not first:
                        self.log(dev["id"], f"{self.display_name(dev)} {'ligou' if on else 'desligou'}{self._who(dev['id'])}")
                elif not first and spec["type"] in ("enum", "boolean") and (spec.get("log") or spec["key"] in mod.LOG_KEYS):
                    self.log(dev["id"], f"{self.display_name(dev)}: {spec['name']} → {mod.format_value(spec, value)}"
                                        f"{self._who(dev['id'])}")
                if mod.is_numeric(spec, value) and spec["readable"] and not spec["writable"]:
                    history[pid] = float(value)
            st[c["key"]] = values
            # números também vão para o histórico a cada 10 minutos, mesmo sem mudar
            last = st.get("history_at", "")
            if last < (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat():
                history.update({pid: float(v) for pid, v in values.items()
                                if pid in by_id and mod.is_numeric(by_id[pid], v) and not by_id[pid]["writable"]})
                st["history_at"] = now_iso()
            self._history(dev, history)
            dev["last_seen"] = now_iso()
            self._save(dev)
            if changed:
                self._emit_device(dev)

    def cloud_spec(self, device_id: int, prop: str) -> dict | None:
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["source"] not in CLOUD:
                return None
            return next((s for s in dev["info"].get("specs") or [] if s["id"] == prop), None)

    def cloud_set(self, device_id: int, prop: str, value, who: str = "") -> tuple[bool, str]:
        """Muda uma propriedade de um aparelho de nuvem (validada pelo perfil). Devolve (ok, mensagem de erro)."""
        with self.lock:
            dev = self.devices.get(device_id)
            if not dev or dev["ignored"] or dev["source"] not in CLOUD:
                return False, "aparelho não encontrado"
            source = dev["source"]
            spec = next((s for s in dev["info"].get("specs") or [] if s["id"] == prop), None)
            info = dict(dev["info"])
        c = CLOUD[source]
        if spec is None:
            return False, "propriedade desconhecida"
        try:
            value = c["mod"].check_value(spec, value)
        except ValueError as e:
            return False, str(e)
        if source == "thinq":
            api = self.thinq_api()
            if api is None:
                return False, "LG ThinQ não configurado"
            target, payload = f"thinq/{info.get('thinq_id')}/control", lg.control_payload(spec, value)
            send = lambda: api.control(info.get("thinq_id"), payload)  # noqa: E731
        else:
            try:
                api = self.st_api()
            except stc.STError as e:
                self.st_error = str(e)
                return False, str(e)
            except Exception as e:
                return False, f"sem resposta do SmartThings ({e.__class__.__name__})"
            if api is None:
                return False, "SmartThings não configurado"
            target, payload = f"smartthings/{info.get('st_id')}/commands", stc.commands(spec, value)
            send = lambda: api.command(info.get("st_id"), payload)  # noqa: E731
        if who:
            self.pending[device_id] = (who, time.time())
        try:
            send()
        except (lg.ThinQError, stc.STError) as e:
            self._cloud_fail(source, e)
            return False, str(e)
        except Exception as e:
            return False, f"sem resposta {c['from']} ({e.__class__.__name__})"
        self._raw(device_id, target, json.dumps(payload, ensure_ascii=False))
        # o aparelho leva alguns segundos para mudar: lê o estado de novo logo depois
        timer = threading.Timer(self.CLOUD_AFTER_CONTROL, self._cloud_refresh_quiet, args=(device_id,))
        timer.daemon = True
        timer.start()
        return True, ""

    def thinq_set(self, device_id: int, prop: str, value, who: str = "") -> tuple[bool, str]:
        return self.cloud_set(device_id, prop, value, who)

    def cloud_poll(self, device_id: int) -> None:
        with self.lock:
            dev = self.devices.get(device_id)
            source = dev["source"] if dev else ""
        if source == "thinq":
            self.thinq_poll(device_id)
        elif source == "smartthings":
            self.st_poll(device_id)

    def _cloud_refresh_quiet(self, device_id: int) -> None:
        try:
            self.cloud_poll(device_id)
        except Exception as e:
            with self.lock:
                dev = self.devices.get(device_id)
            if dev and dev["source"] == "smartthings":
                self.st_error = str(e)
            else:
                self.thinq_error = str(e)

    def _cloud_fail(self, source: str, e: Exception) -> None:
        if source == "thinq":
            self._thinq_fail(e)
        else:
            self._st_fail(e)

    def _cloud_power_command(self, dev: dict, command: str, value: str, who: str) -> tuple[bool, str]:
        """POWER/POWER1 ON|OFF|TOGGLE (cartões, app e agendamentos) para aparelhos de nuvem. Chamado com o lock."""
        c = CLOUD[dev["source"]]
        if command.upper() not in ("POWER", "POWER1"):
            return False, f"aparelhos {c['brand']} só aceitam ligar e desligar por comando"
        spec = c["mod"].power_spec(dev["info"].get("specs") or [])
        if spec is None:
            return False, f"este aparelho {c['brand']} não liga nem desliga pela API"
        v = value.upper()
        if v == "TOGGLE":
            v = "OFF" if dev["state"].get("power", {}).get("1") == "ON" else "ON"
        if v not in ("ON", "OFF"):
            return False, "use ON, OFF ou TOGGLE"
        device_id = dev["id"]
        target = c["mod"].POWER_ON if v == "ON" else c["mod"].POWER_OFF
        self.lock.release()  # a chamada à nuvem pode demorar: não segura o lock
        try:
            return self.cloud_set(device_id, spec["id"], target, who)
        finally:
            self.lock.acquire()

    def _cloud_public(self, dev: dict) -> dict:
        c = CLOUD[dev["source"]]
        mod = c["mod"]
        info, st = dev["info"], dev["state"]
        specs = info.get("specs") or []
        values = st.get(c["key"]) or {}
        power = mod.power_spec(specs)
        relays = []
        relay_type = ((info.get("relays") or [{}])[0]).get("type") or "relay"
        on = st.get("power", {}).get("1") == "ON"
        if power:
            relays = [{"index": 1, "type": relay_type, "name": self.relay_name(dev, 1), "state": st.get("power", {}).get("1")}]
        sensors, properties = [], []
        for s in specs:
            v = values.get(s["id"])
            if not s["readable"] and not s["writable"]:
                continue
            if power and s["id"] == power["id"]:
                continue
            if mod.is_numeric(s, v) and not s["writable"]:
                sensors.append({"key": s["id"], "name": s["name"], "unit": s["unit"], "value": v,
                                "icon": cloud.sensor_icon(s), "source": ""})
                continue
            if s["id"] == "error" and not v:
                continue
            if v is None and not s["writable"]:
                continue
            p = {"id": s["id"], "name": s["name"], "type": s["type"], "writable": s["writable"], "unit": s["unit"],
                 "value": v, "text": mod.format_value(s, v)}
            if s.get("options") is not None:
                p["options"] = [{"value": o, "label": mod.format_value(s, o)} for o in s["options"]]
            if s["type"] == "range":
                p.update(min=s.get("min"), max=s.get("max"), step=s.get("step"))
            properties.append(p)
        if dev["source"] == "smartthings":
            status = stc.status(specs, values, power, on, light=relay_type == "light")
        else:
            status = lg.status(specs, values, power, on)
        room = self.rooms.get(dev["room_id"]) if dev["room_id"] else None
        return {
            "id": dev["id"], "topic": dev["topic"], "name": self.display_name(dev),
            "kind": "appliance", "room_id": dev["room_id"], "room": room["name"] if room else "",
            "hidden": bool(dev["hidden"]), "online": dev["online"], "last_seen": dev["last_seen"],
            "source": dev["source"], "ip": "", "mac": "", "model": info.get("model", ""), "firmware": "",
            "hostname": "", "web_url": "", "relays": relays, "light": None, "shutters": {},
            "sensors": sensors, "energy": None, "wifi": None, "uptime": "",
            "icon": info.get("icon", "appliance"), "type_name": info.get("type_name", c["type"]),
            "status": status, "properties": properties,
        }

    # ------------------------------------------------------------------ LG ThinQ

    THINQ_POLL = 120        # segundos entre leituras do estado de cada aparelho
    THINQ_LIST = 30 * 60    # segundos entre atualizações da lista de aparelhos da conta

    def thinq_api(self) -> lg.ThinQApi | None:
        c = self.thinq_cfg
        if not c["token"]:
            return None
        return lg.ThinQApi(c["token"], c["country"], c["client_id"], http=self._thinq_http)

    def thinq_configure(self, token: str, country: str, client_id: str) -> None:
        self.thinq_cfg.update(token=token, country=country, client_id=client_id)
        self.thinq_error = ""
        self._thinq_list_at = 0.0
        self._thinq_backoff_until = 0.0
        self._thinq_wake.set()

    def thinq_devices(self) -> list[dict]:
        return self.cloud_devices("thinq")

    def _thinq_fail(self, e: Exception) -> None:
        self.thinq_error = str(e)
        if isinstance(e, lg.ThinQError) and e.code == "1306":
            self._thinq_backoff_until = time.time() + 15 * 60

    def thinq_sync(self, force_list: bool = False) -> bool:
        """Atualiza a lista de aparelhos (de tempos em tempos) e lê o estado de todos. Devolve se deu certo."""
        api = self.thinq_api()
        if api is None or time.time() < self._thinq_backoff_until:
            return False
        try:
            if force_list or time.time() - self._thinq_list_at > self.THINQ_LIST:
                self._thinq_load_list(api)
            for dev in self.thinq_devices():
                if not dev["ignored"]:
                    self.thinq_poll(dev["id"], api)
        except lg.ThinQError as e:
            self._thinq_fail(e)
            return False
        except Exception as e:  # rede fora do ar, resposta estranha
            self.thinq_error = f"sem resposta da LG ({e.__class__.__name__})"
            return False
        self.thinq_error = ""
        self.thinq_synced = now_iso()
        return True

    def _thinq_load_list(self, api: lg.ThinQApi) -> None:
        items = api.devices()
        seen = set()
        for item in items if isinstance(items, list) else []:
            device_id = str(item.get("deviceId") or "")
            if not device_id:
                continue
            seen.add(device_id)
            info_in = item.get("deviceInfo") or {}
            dtype = info_in.get("deviceType", "")
            try:
                profile = api.profile(device_id)
            except lg.ThinQError:
                profile = {}
            specs = lg.parse_profile(profile) if profile else []
            type_name, icon = lg.DEVICE_TYPES.get(dtype, ("Aparelho LG", "appliance"))
            self._cloud_load("thinq", f"thinq-{device_id}", f"Aparelho LG encontrado: {info_in.get('alias') or dtype}",
                             dict(thinq_id=device_id, thinq_type=dtype, type_name=type_name, icon=icon,
                                  device_name=info_in.get("alias") or type_name, model=info_in.get("modelName", "")),
                             specs)
        self._cloud_mark_removed("thinq", "thinq_id", seen)
        self._thinq_list_at = time.time()

    def thinq_poll(self, device_id: int, api: lg.ThinQApi | None = None) -> None:
        api = api or self.thinq_api()
        with self.lock:
            dev = self.devices.get(device_id)
            if api is None or not dev or dev["source"] != "thinq" or dev["info"].get("removed"):
                return
            thinq_id = dev["info"]["thinq_id"]
            specs = dev["info"].get("specs") or []
        try:
            state = api.state(thinq_id)
        except lg.ThinQError as e:
            if e.code in ("1222", "1205", "1213", "1217"):  # desconectado ou fora da conta
                self._cloud_offline(device_id)
                return
            raise
        self._cloud_apply(device_id, lg.parse_state(state, specs))

    def _thinq_loop(self) -> None:
        while not self._stop.is_set():
            woke = self._thinq_wake.wait(self.THINQ_POLL)
            self._thinq_wake.clear()
            if self._stop.is_set():
                return
            try:
                self.thinq_sync(force_list=woke)
            except Exception as e:
                print(f"[MyHome] LG ThinQ falhou: {e!r}", flush=True)

    # ------------------------------------------------------------------ Samsung SmartThings

    ST_POLL = 90            # segundos entre leituras do estado de cada aparelho
    ST_LIST = 30 * 60       # segundos entre atualizações da lista de aparelhos da conta
    ST_KEYS = ("client_id", "client_secret", "redirect_uri", "access_token", "refresh_token", "expires_at")

    def st_ready(self) -> bool:
        c = self.st_cfg
        return bool(c["client_id"] and c["client_secret"] and c["refresh_token"])

    def _st_store(self, **values) -> None:
        """Guarda a configuração do SmartThings no banco (o refresh token muda a cada renovação)."""
        with self.lock:
            self.st_cfg.update(values)
            for k, v in values.items():
                self.conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                                  "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (f"st_{k}", str(v)))
            self.conn.commit()

    def _st_tokens(self, tokens: dict) -> None:
        self._st_store(access_token=tokens["access_token"],
                       refresh_token=tokens.get("refresh_token") or self.st_cfg["refresh_token"],
                       expires_at=int(time.time() + int(tokens.get("expires_in") or 86400)))

    def st_configure(self, client_id: str, client_secret: str, redirect_uri: str) -> None:
        changed = (client_id, client_secret) != (self.st_cfg["client_id"], self.st_cfg["client_secret"])
        self._st_store(client_id=client_id, client_secret=client_secret, redirect_uri=redirect_uri)
        if changed:  # outro app OAuth: os tokens antigos não valem mais
            self._st_store(access_token="", refresh_token="", expires_at=0)
        self.st_error = ""

    def st_disconnect(self) -> None:
        self._st_store(**{k: "" for k in self.ST_KEYS})
        self.st_error = ""
        self.st_synced = ""

    def st_authorize(self, code: str) -> None:
        """Troca o código do login da Samsung pelos tokens (levanta STError)."""
        c = self.st_cfg
        tokens = stc.exchange_code(c["client_id"], c["client_secret"], code, c["redirect_uri"], http=self._st_http)
        self._st_tokens(tokens)
        self.st_error = ""
        self._st_list_at = 0.0
        self._st_backoff_until = 0.0
        self._st_wake.set()

    def st_api(self) -> stc.SmartThingsApi | None:
        """Cliente com um token válido: renova o acesso (24 h) pelo refresh token quando falta pouco."""
        if not self.st_ready():
            return None
        with self._st_token_lock:
            c = self.st_cfg
            if not c["access_token"] or float(c["expires_at"] or 0) - time.time() < 600:
                try:
                    tokens = stc.refresh(c["client_id"], c["client_secret"], c["refresh_token"], http=self._st_http)
                except stc.STError as e:
                    if e.code == 401:  # refresh token vencido (30 dias sem uso) ou app apagado
                        self._st_store(access_token="", refresh_token="", expires_at=0)
                    raise
                self._st_tokens(tokens)
            return stc.SmartThingsApi(self.st_cfg["access_token"], http=self._st_http)

    def st_devices(self) -> list[dict]:
        return self.cloud_devices("smartthings")

    def _st_fail(self, e: Exception) -> None:
        self.st_error = str(e)
        if isinstance(e, stc.STError) and e.code == 429:
            self._st_backoff_until = time.time() + 5 * 60
        if isinstance(e, stc.STError) and e.code == 401:
            self._st_store(expires_at=0)  # tenta renovar o acesso na próxima vez

    def st_sync(self, force_list: bool = False) -> bool:
        """Atualiza a lista de aparelhos (de tempos em tempos) e lê o estado de todos. Devolve se deu certo."""
        if not self.st_ready() or time.time() < self._st_backoff_until:
            return False
        try:
            api = self.st_api()
            if force_list or time.time() - self._st_list_at > self.ST_LIST:
                self._st_load_list(api)
            else:
                for dev in self.st_devices():
                    if not dev["ignored"]:
                        self.st_poll(dev["id"], api)
        except stc.STError as e:
            self._st_fail(e)
            return False
        except Exception as e:  # rede fora do ar, resposta estranha
            self.st_error = f"sem resposta do SmartThings ({e.__class__.__name__})"
            return False
        self.st_error = ""
        self.st_synced = now_iso()
        return True

    def _st_load_list(self, api: stc.SmartThingsApi) -> None:
        seen = set()
        for item in api.devices():
            st_id = str(item.get("deviceId") or "")
            if not stc.valid_id(st_id):
                continue
            seen.add(st_id)
            try:
                status = api.status(st_id)
            except stc.STError as e:
                if e.code in (401, 429):
                    raise
                status = {}
            specs = stc.parse_device(item, status)
            type_name, icon = stc.device_type(item)
            label = item.get("label") or item.get("name") or type_name
            ocf = item.get("ocf") or {}
            model = ocf.get("modelNumber") or item.get("deviceTypeName") or item.get("manufacturerName") or ""
            light = stc.is_light(item, specs)
            device_id = self._cloud_load(
                "smartthings", f"st-{st_id}", f"Aparelho SmartThings encontrado: {label}",
                dict(st_id=st_id, type_name=type_name, icon=icon, device_name=label, model=str(model)[:80],
                     categories=stc.categories(item)), specs, relay_type="light" if light else "relay")
            with self.lock:
                dev = self.devices.get(device_id)
                skip = not dev or dev["ignored"]
            if not skip and status:
                self._st_apply_health(device_id, api, st_id, status)
        self._cloud_mark_removed("smartthings", "st_id", seen)
        self._st_list_at = time.time()

    def st_poll(self, device_id: int, api: stc.SmartThingsApi | None = None) -> None:
        api = api or self.st_api()
        with self.lock:
            dev = self.devices.get(device_id)
            if api is None or not dev or dev["source"] != "smartthings" or dev["info"].get("removed"):
                return
            st_id = dev["info"]["st_id"]
        try:
            status = api.status(st_id)
        except stc.STError as e:
            if e.code == 404:
                self._cloud_offline(device_id)
                return
            raise
        self._st_apply_health(device_id, api, st_id, status)

    def _st_apply_health(self, device_id: int, api: stc.SmartThingsApi, st_id: str, status: dict) -> None:
        try:
            health = api.health(st_id).get("state")
        except stc.STError as e:
            if e.code in (401, 429):
                raise
            health = None
        if health == "OFFLINE":
            self._cloud_offline(device_id)
            return
        with self.lock:
            dev = self.devices.get(device_id)
            specs = (dev["info"].get("specs") or []) if dev else []
        self._cloud_apply(device_id, stc.parse_status(status, specs))

    def _st_loop(self) -> None:
        while not self._stop.is_set():
            woke = self._st_wake.wait(self.ST_POLL)
            self._st_wake.clear()
            if self._stop.is_set():
                return
            try:
                self.st_sync(force_list=woke)
            except Exception as e:
                print(f"[MyHome] SmartThings falhou: {e!r}", flush=True)


CLOUD = {
    "thinq": {"mod": lg, "key": "thinq", "brand": "LG", "type": "Aparelho LG", "from": "da LG"},
    "smartthings": {"mod": stc, "key": "smartthings", "brand": "SmartThings", "type": "Aparelho SmartThings",
                    "from": "do SmartThings"},
}


def _is_online(topic: str, data, dev: dict | None) -> bool:
    text = data if isinstance(data, str) else ""
    online = (dev["info"].get("online_text") if dev else None) or "Online"
    return text.strip().lower() == online.lower()


def _http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.read()
