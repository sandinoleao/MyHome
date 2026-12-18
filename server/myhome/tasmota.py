"""Interpretação das mensagens MQTT do Tasmota (funções puras, sem rede).

Tópicos usados (FullTopic padrão "%prefix%/%topic%/"):

- tasmota/discovery/<MAC>/config   descoberta nativa (SetOption19 0): nome, IP, relés, tipo de luz
- tasmota/discovery/<MAC>/sensors  sensores presentes
- tele/<topic>/LWT                 Online / Offline
- tele/<topic>/STATE               relés, dimmer, cor, Wi-Fi, uptime
- tele/<topic>/SENSOR              temperatura, umidade, energia...
- stat/<topic>/RESULT              resposta a comandos (POWER, Dimmer...)
- stat/<topic>/POWER<n>            estado de um relé
- stat/<topic>/STATUS<n>           resposta a "Status 0"
- cmnd/<topic>/<comando>           envio de comandos
"""
import json
import re

DEFAULT_FULLTOPIC = "%prefix%/%topic%/"
DEFAULT_PREFIXES = ["cmnd", "stat", "tele"]

# Tipos de relé da descoberta ("rl"): 0 nenhum, 1 relé, 2 luz, 3 persiana.
RELAY_TYPES = {1: "relay", 2: "light", 3: "shutter"}

# Subtipo de luz ("lt_st"): o que a luz aceita.
LIGHT_TYPES = {
    0: [],
    1: ["dimmer"],
    2: ["dimmer", "ct"],
    3: ["dimmer", "color"],
    4: ["dimmer", "color", "white"],
    5: ["dimmer", "color", "ct"],
}

POWER_KEY = re.compile(r"^POWER(\d{0,2})$")
LIGHT_KEYS = ("Dimmer", "Color", "HSBColor", "CT", "White", "Fade", "Speed", "Scheme", "Channel")

# Unidades das medidas mais comuns de tele/SENSOR.
UNITS = {
    "Temperature": "°C", "DewPoint": "°C", "Humidity": "%", "Pressure": "hPa", "SeaPressure": "hPa",
    "Illuminance": "lx", "Gas": "kΩ", "CarbonDioxide": "ppm", "eCO2": "ppm", "TVOC": "ppb",
    "PM2.5": "µg/m³", "PM10": "µg/m³", "PM1": "µg/m³", "Distance": "cm",
    "Power": "W", "ApparentPower": "VA", "ReactivePower": "var", "Factor": "", "Voltage": "V", "Current": "A",
    "Total": "kWh", "Today": "kWh", "Yesterday": "kWh", "Period": "Wh", "Frequency": "Hz",
    "Position": "%",
}

NAMES = {
    "Temperature": "Temperatura", "DewPoint": "Ponto de orvalho", "Humidity": "Umidade", "Pressure": "Pressão",
    "SeaPressure": "Pressão (nível do mar)", "Illuminance": "Iluminância", "Gas": "Gás",
    "CarbonDioxide": "CO₂", "eCO2": "eCO₂", "TVOC": "TVOC", "Distance": "Distância",
    "Power": "Potência", "ApparentPower": "Potência aparente", "ReactivePower": "Potência reativa",
    "Factor": "Fator de potência", "Voltage": "Tensão", "Current": "Corrente", "Total": "Energia total",
    "Today": "Energia hoje", "Yesterday": "Energia ontem", "Period": "Energia no período", "Frequency": "Frequência",
    "Position": "Posição",
}

# Leituras de sensores que não entram no histórico (texto, datas, metadados).
SKIP_SENSOR_KEYS = {"Time", "TempUnit", "PressureUnit", "SpeedUnit", "TotalStartTime", "Id", "Direction", "Target"}


def parse_json(payload: bytes | str):
    """JSON da mensagem; texto simples (ex.: "ON") volta como str."""
    text = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else str(payload)
    text = text.strip()
    if text.startswith("{") or text.startswith("["):
        try:
            return json.loads(text)
        except ValueError:
            return text
    return text


def topic_pattern(fulltopic: str, topic: str, prefix: str) -> str:
    """Prefixo dos tópicos de um aparelho, ex.: ("%prefix%/%topic%/", "sala", "cmnd") -> "cmnd/sala/"."""
    ft = fulltopic or DEFAULT_FULLTOPIC
    if not ft.endswith("/"):
        ft += "/"
    return ft.replace("%prefix%", prefix).replace("%topic%", topic)


def split_topic(mqtt_topic: str) -> tuple[str, str, str] | None:
    """Tópico no formato padrão -> (prefixo, topic, sufixo); None se não for do Tasmota."""
    parts = mqtt_topic.split("/")
    if len(parts) < 3 or parts[0] not in ("stat", "tele"):
        return None
    return parts[0], "/".join(parts[1:-1]), parts[-1]


def parse_discovery(cfg: dict) -> dict:
    """Mensagem tasmota/discovery/<MAC>/config -> dados do aparelho."""
    relays = []
    names = cfg.get("fn") or []
    # SetOption30 1: "trate meus relés como luz" (ex.: Sonoff Basic acendendo uma lâmpada comum)
    so = cfg.get("so") if isinstance(cfg.get("so"), dict) else {}
    hass_light = str(so.get("30", 0)) == "1"
    for i, kind in enumerate(cfg.get("rl") or []):
        if kind in RELAY_TYPES:
            rtype = RELAY_TYPES[kind]
            if rtype == "relay" and hass_light:
                rtype = "light"
            relays.append({"index": i + 1, "type": rtype,
                           "name": (names[i] if i < len(names) and names[i] else "")})
    lt = cfg.get("lt_st") or 0
    return {
        "topic": cfg.get("t", ""),
        "mac": normalize_mac(cfg.get("mac", "")),
        "ip": cfg.get("ip", ""),
        "device_name": cfg.get("dn", ""),
        "hostname": cfg.get("hn", ""),
        "model": cfg.get("md", ""),
        "firmware": cfg.get("sw", ""),
        "fulltopic": cfg.get("ft") or DEFAULT_FULLTOPIC,
        "prefixes": cfg.get("tp") or DEFAULT_PREFIXES,
        "offline_text": cfg.get("ofln", "Offline"),
        "online_text": cfg.get("onln", "Online"),
        "relays": relays,
        "light": LIGHT_TYPES.get(lt, []),
        "shutter": any(r["type"] == "shutter" for r in relays),
        "hass_light": hass_light,
    }


def normalize_mac(mac: str) -> str:
    return re.sub(r"[^0-9A-Fa-f]", "", mac or "").upper()


def power_states(data: dict) -> dict[int, str]:
    """{"POWER":"ON","POWER2":"OFF"} -> {1: "ON", 2: "OFF"}."""
    out = {}
    for key, value in data.items():
        m = POWER_KEY.match(key)
        if m and isinstance(value, str):
            out[int(m.group(1) or 1)] = value.upper()
    return out


def light_state(data: dict) -> dict:
    """Campos de luz de STATE/RESULT: dimmer, cor (RRGGBB), temperatura de cor, branco."""
    out = {}
    if isinstance(data.get("Dimmer"), (int, float)):
        out["dimmer"] = int(data["Dimmer"])
    if "Color" in data:
        hexcolor = color_to_hex(data["Color"])
        if hexcolor:
            out["color"] = hexcolor
    if isinstance(data.get("HSBColor"), str):
        try:
            h, s, b = (int(x) for x in data["HSBColor"].split(","))
            out["hsb"] = [h, s, b]
        except ValueError:
            pass
    if isinstance(data.get("CT"), (int, float)):
        out["ct"] = int(data["CT"])
    if isinstance(data.get("White"), (int, float)):
        out["white"] = int(data["White"])
    return out


def color_to_hex(value) -> str:
    """Cor do Tasmota ("FF8000", "FF800000", "255,128,0") -> "FF8000" (só RGB)."""
    if isinstance(value, str):
        v = value.strip().lstrip("#")
        if "," in v:
            try:
                parts = [int(x) for x in v.split(",")]
            except ValueError:
                return ""
            if len(parts) >= 3:
                return "".join(f"{max(0, min(255, p)):02X}" for p in parts[:3])
            return ""
        if re.fullmatch(r"[0-9A-Fa-f]{6,10}", v):
            return v[:6].upper()
    return ""


def flatten_sensors(data: dict) -> dict[str, float]:
    """tele/SENSOR -> {"AM2301.Temperature": 23.4, "ENERGY.Power": 12.0, ...} (só números)."""
    out: dict[str, float] = {}

    def walk(prefix: str, value):
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            out[prefix] = float(value)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k in SKIP_SENSOR_KEYS:
                    continue
                walk(f"{prefix}.{k}" if prefix else k, v)
        elif isinstance(value, list) and prefix.endswith(("Voltage", "Current", "Power", "Factor")):
            # Medidores de várias fases: guarda a soma (potência) ou a primeira fase.
            nums = [v for v in value if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if nums:
                out[prefix] = float(sum(nums) if prefix.endswith("Power") else nums[0])

    for key, value in data.items():
        if key not in SKIP_SENSOR_KEYS:
            walk(key, value)
    return out


def sensor_label(key: str) -> tuple[str, str]:
    """"AM2301.Temperature" -> ("Temperatura", "°C"); chaves desconhecidas mantêm o nome."""
    last = key.rsplit(".", 1)[-1]
    unit = UNITS.get(last, "")
    name = NAMES.get(last, last)
    return name, unit


# Ordem de exibição das medidas (as demais vêm depois, em ordem alfabética).
SENSOR_ORDER = ["Temperature", "Humidity", "DewPoint", "Pressure", "SeaPressure", "Illuminance", "CarbonDioxide",
                "eCO2", "TVOC", "PM1", "PM2.5", "PM10", "Distance", "Position", "Power", "Voltage", "Current",
                "Factor", "Today", "Yesterday", "Total", "ApparentPower", "ReactivePower", "Frequency", "Period"]


def sensor_order(key: str) -> tuple:
    last = key.rsplit(".", 1)[-1]
    return (SENSOR_ORDER.index(last) if last in SENSOR_ORDER else len(SENSOR_ORDER), key)


def sensor_icon(key: str) -> str:
    last = key.rsplit(".", 1)[-1]
    if last in ("Temperature", "DewPoint"):
        return "thermometer"
    if last == "Humidity":
        return "water"
    if key.startswith("ENERGY.") or last in ("Power", "Voltage", "Current"):
        return "flash"
    if last == "Illuminance":
        return "brightness"
    return "gauge"


def merge_status(data: dict) -> dict:
    """Resposta a "Status 0" (STATUS0 ou STATUS, STATUS2...) -> campos do aparelho, estado e sensores."""
    out: dict = {}
    st = data.get("Status")
    if isinstance(st, dict):
        if st.get("DeviceName"):
            out["device_name"] = st["DeviceName"]
        names = st.get("FriendlyName")
        if isinstance(names, list):
            out["friendly_names"] = names
        if st.get("Topic"):
            out["topic"] = st["Topic"]
    fwr = data.get("StatusFWR")
    if isinstance(fwr, dict) and fwr.get("Version"):
        out["firmware"] = fwr["Version"]
    net = data.get("StatusNET")
    if isinstance(net, dict):
        if net.get("IPAddress"):
            out["ip"] = net["IPAddress"]
        if net.get("Hostname"):
            out["hostname"] = net["Hostname"]
        if net.get("Mac"):
            out["mac"] = normalize_mac(net["Mac"])
    if isinstance(data.get("StatusSTS"), dict):
        out["state"] = data["StatusSTS"]
    if isinstance(data.get("StatusSNS"), dict):
        out["sensors"] = data["StatusSNS"]
    return out


# ---------------------------------------------------------------- comandos

# Comandos que qualquer usuário pode enviar (o valor também é conferido).
USER_COMMANDS = [
    (re.compile(r"^POWER\d{0,2}$", re.I), re.compile(r"^(ON|OFF|TOGGLE|0|1|2)$", re.I)),
    (re.compile(r"^Dimmer\d?$", re.I), re.compile(r"^(\d{1,3}|\+|-)$")),
    (re.compile(r"^Color\d?$", re.I), re.compile(r"^#?[0-9A-Fa-f]{6,10}$|^\d{1,3}(,\d{1,3}){2,4}$")),
    (re.compile(r"^HSBColor\d?$", re.I), re.compile(r"^\d{1,3}(,\d{1,3}){0,2}$")),
    (re.compile(r"^CT$", re.I), re.compile(r"^\d{3}$")),
    (re.compile(r"^White$", re.I), re.compile(r"^\d{1,3}$")),
    (re.compile(r"^(Fade|Speed|Scheme)$", re.I), re.compile(r"^\d{1,3}$")),
    (re.compile(r"^ShutterPosition\d?$", re.I), re.compile(r"^\d{1,3}$")),
    (re.compile(r"^Shutter(Open|Close|Stop|Toggle)\d?$", re.I), re.compile(r"^$")),
]

COMMAND_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")


def command_allowed(command: str, value: str, is_admin: bool) -> bool:
    """Usuário comum: só controle (ligar, dimmer, cor...). Administrador: qualquer comando."""
    if not COMMAND_NAME.match(command or "") or "\n" in value or "\r" in value or len(value) > 200:
        return False
    if is_admin:
        return True
    return any(c.match(command) and v.match(value) for c, v in USER_COMMANDS)
