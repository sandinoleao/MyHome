"""Samsung SmartThings: API oficial (api.smartthings.com) com login OAuth e leitura das "capabilities".

Cada aparelho do SmartThings tem componentes (main, cooler, freezer...) e, em cada um, capabilities
padronizadas (switch, switchLevel, temperatureMeasurement, airConditionerMode...). O MyHome conhece as mais
comuns e monta medidas e controles a partir delas, sem código específico por modelo.

Os tokens pessoais do SmartThings valem só 24 horas; por isso o acesso é por OAuth: o administrador cria
um app OAuth na própria conta (SmartThings CLI), entra com a Samsung uma vez e o MyHome renova o acesso
sozinho com o refresh token.

Formato da API: https://developer.smartthings.com/docs/api/public
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import cloud
from .cloud import check_value, humanize, is_numeric  # noqa: F401 (usadas pelo hub)

API = "https://api.smartthings.com/v1"
AUTHORIZE_URL = "https://api.smartthings.com/oauth/authorize"
TOKEN_URL = "https://auth-global.api.smartthings.com/oauth/token"
SCOPES = "r:devices:* x:devices:*"

ERRORS = {
    401: "acesso expirado ou recusado: entre de novo com a Samsung",
    403: "sem permissão: confira os escopos do app OAuth (r:devices:* e x:devices:*)",
    404: "aparelho não encontrado no SmartThings",
    409: "o aparelho não aceita esse comando agora",
    422: "comando inválido para este aparelho",
    429: "limite de chamadas ao SmartThings atingido; tente mais tarde",
}


class STError(Exception):
    def __init__(self, status: int, message: str = ""):
        self.code = status
        if status >= 500:
            text = "SmartThings fora do ar; tente mais tarde"
        else:
            text = ERRORS.get(status) or message or f"erro {status}"
        super().__init__(text)


def _urllib_http(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _json(raw: bytes):
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return {}


class SmartThingsApi:
    """Cliente síncrono. http(method, url, headers, body) -> (status, corpo) substitui a rede nos testes."""

    def __init__(self, token: str, http=None):
        self.token = token
        self._http = http or _urllib_http

    def request(self, method: str, path: str, body: dict | None = None):
        url = path if path.startswith(API + "/") else f"{API}/{path}"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json",
                   "Content-Type": "application/json"}
        status, raw = self._http(method, url, headers, json.dumps(body).encode() if body is not None else None)
        payload = _json(raw)
        if 200 <= status < 300:
            return payload
        err = payload.get("error") if isinstance(payload, dict) else None
        raise STError(status, str((err or {}).get("message", "")) if isinstance(err, dict) else "")

    def devices(self) -> list[dict]:
        out, path, pages = [], "devices", 0
        while path and pages < 20:
            payload = self.request("GET", path) or {}
            out.extend(i for i in payload.get("items") or [] if isinstance(i, dict))
            nxt = ((payload.get("_links") or {}).get("next") or {}).get("href") or ""
            path = nxt if nxt.startswith(API + "/") else ""  # só segue páginas da própria API
            pages += 1
        return out

    def status(self, device_id: str) -> dict:
        return self.request("GET", f"devices/{_q(device_id)}/status") or {}

    def health(self, device_id: str) -> dict:
        return self.request("GET", f"devices/{_q(device_id)}/health") or {}

    def command(self, device_id: str, commands: list[dict]):
        return self.request("POST", f"devices/{_q(device_id)}/commands", {"commands": commands})


def _q(text: str) -> str:
    return urllib.parse.quote(str(text), safe="")


# ---------------------------------------------------------------------- OAuth

def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri,
        "scope": SCOPES, "state": state})


def token_request(client_id: str, client_secret: str, data: dict, http=None) -> dict:
    """Troca um código (ou refresh token) por tokens: {access_token, refresh_token, expires_in}."""
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    headers = {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded",
               "Accept": "application/json"}
    body = urllib.parse.urlencode({**data, "client_id": client_id}).encode()
    status, raw = (http or _urllib_http)("POST", TOKEN_URL, headers, body)
    payload = _json(raw)
    if 200 <= status < 300 and isinstance(payload, dict) and payload.get("access_token"):
        return payload
    desc = payload.get("error_description") or payload.get("error") if isinstance(payload, dict) else ""
    if status in (400, 401):
        raise STError(401, "")
    raise STError(status, str(desc or ""))


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str, http=None) -> dict:
    return token_request(client_id, client_secret,
                         {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri}, http)


def refresh(client_id: str, client_secret: str, refresh_token: str, http=None) -> dict:
    return token_request(client_id, client_secret, {"grant_type": "refresh_token", "refresh_token": refresh_token}, http)


def code_from_input(text: str) -> tuple[str, str | None]:
    """Aceita o código sozinho ou o endereço inteiro para onde a Samsung mandou (…?code=X&state=Y)."""
    text = (text or "").strip()
    if "code=" in text:
        query = urllib.parse.urlparse(text).query or text.split("?", 1)[-1]
        params = urllib.parse.parse_qs(query)
        return (params.get("code") or [""])[0], (params.get("state") or [None])[0]
    return text, None


# ---------------------------------------------------------------------- nomes em português

# Categoria do componente main -> (nome do tipo, ícone)
CATEGORIES = {
    "Light": ("Luz", "lightbulb"), "Switch": ("Interruptor", "plug"), "SmartPlug": ("Tomada", "plug"),
    "Television": ("TV", "television"), "Washer": ("Lavadora", "washer"), "Dryer": ("Secadora", "dryer"),
    "WasherDryer": ("Lava e seca", "washer"), "Refrigerator": ("Geladeira", "fridge"),
    "KimchiRefrigerator": ("Geladeira", "fridge"), "AirConditioner": ("Ar-condicionado", "air-conditioner"),
    "AirPurifier": ("Purificador de ar", "air-purifier"), "Dishwasher": ("Lava-louças", "dishwasher"),
    "Oven": ("Forno", "stove"), "Range": ("Fogão", "stove"), "Cooktop": ("Cooktop", "stove"),
    "Microwave": ("Micro-ondas", "microwave"), "RobotCleaner": ("Robô aspirador", "robot-vacuum"),
    "Thermostat": ("Termostato", "thermometer"), "MotionSensor": ("Sensor de movimento", "motion"),
    "ContactSensor": ("Sensor de abertura", "door"), "PresenceSensor": ("Sensor de presença", "account"),
    "MobilePresence": ("Presença do celular", "account"), "LeakSensor": ("Sensor de vazamento", "water"),
    "SmokeDetector": ("Detector de fumaça", "smoke"), "SmartLock": ("Fechadura", "lock"),
    "GarageDoor": ("Portão", "garage"), "Blind": ("Persiana", "shutter"), "Curtain": ("Cortina", "shutter"),
    "Shade": ("Persiana", "shutter"), "Fan": ("Ventilador", "fan"), "Speaker": ("Caixa de som", "speaker"),
    "NetworkAudio": ("Caixa de som", "speaker"), "Soundbar": ("Soundbar", "speaker"), "Camera": ("Câmera", "cctv"),
    "Hub": ("Hub SmartThings", "smartthings"), "Valve": ("Válvula", "valve"), "WaterValve": ("Válvula", "valve"),
    "Humidifier": ("Umidificador", "humidifier"), "Dehumidifier": ("Desumidificador", "humidifier"),
    "WaterHeater": ("Aquecedor de água", "water-boiler"), "Siren": ("Sirene", "smoke"),
    "MultiFunctionalSensor": ("Sensor", "thermometer"), "TempSensor": ("Sensor de temperatura", "thermometer"),
    "HumiditySensor": ("Sensor de umidade", "water"), "Button": ("Botão", "power"),
    "RemoteController": ("Controle", "power"),
}

COMPONENTS = {
    "cooler": "Refrigerador", "freezer": "Freezer", "icemaker": "Gelo", "icemaker-02": "Gelo 2",
    "onedoor": "Porta", "cvroom": "Compartimento flex", "hood": "Coifa", "sub": "Secundário",
}

VALUES = {
    "on": "Ligado", "off": "Desligado", "open": "Aberto", "closed": "Fechado", "opening": "Abrindo",
    "closing": "Fechando", "partially open": "Parcialmente aberto", "unknown": "Desconhecido",
    "active": "Movimento", "inactive": "Sem movimento", "present": "Presente", "not present": "Ausente",
    "dry": "Seco", "wet": "Vazamento!", "clear": "Normal", "detected": "Detectado!", "tested": "Testado",
    "locked": "Trancada", "unlocked": "Destrancada", "unlocked with timeout": "Destrancada",
    "run": "Em funcionamento", "stop": "Parado", "pause": "Pausado", "ready": "Pronto",
    "none": "Nenhum", "finish": "Fim", "wash": "Lavando", "rinse": "Enxaguando", "spin": "Centrifugando",
    "weightSensing": "Pesando", "drying": "Secando", "cooling": "Resfriando", "delayWash": "Início agendado",
    "preWash": "Pré-lavagem", "airWash": "Lavagem a ar", "wrinklePrevent": "Antirrugas", "dryCooling": "Resfriando",
    "aIRinse": "Enxaguando", "aISpin": "Centrifugando", "aIWash": "Lavando", "prewash": "Pré-lavagem",
    "cool": "Refrigerar", "heat": "Aquecer", "auto": "Automático", "fan": "Ventilar", "wind": "Ventilar",
    "fanOnly": "Ventilar", "dryMode": "Desumidificar", "aIComfort": "Conforto IA", "emergency heat": "Aquecimento de emergência",
    "idle": "Parado", "heating": "Aquecendo", "fan only": "Ventilando", "pending cool": "Aguardando",
    "pending heat": "Aguardando", "low": "Baixa", "medium": "Média", "high": "Alta", "turbo": "Turbo",
    "sleep": "Silencioso", "smart": "Inteligente", "circulate": "Circular", "followschedule": "Seguir agenda",
    "muted": "Mudo", "unmuted": "Com som", "playing": "Tocando", "paused": "Pausado", "stopped": "Parado",
    "fast forwarding": "Avançando", "rewinding": "Voltando", "buffering": "Carregando",
    "cleaning": "Limpando", "homing": "Voltando à base", "charging": "Carregando", "powerOff": "Desligado",
    "alarm": "Alarme", "reserve": "Agendado", "point": "Limpeza localizada", "after": "Depois",
    "part": "Parcial", "repeat": "Repetir", "manual": "Manual", "map": "Mapa",
    "good": "Boa", "normal": "Normal", "moderate": "Moderada", "poor": "Ruim", "veryPoor": "Muito ruim",
    "pushed": "Apertado", "held": "Segurado", "double": "Duplo",
    "fixed": "Fixo", "swing": "Oscilar", "all": "Todas as direções", "vertical": "Vertical", "horizontal": "Horizontal",
    "indirect": "Indireto", "direct": "Direto", "fixedCenter": "Centro", "fixedLeft": "Esquerda", "fixedRight": "Direita",
}


def value_label(value) -> str:
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        return VALUES.get(value, humanize(value))
    return str(value)


def format_value(spec: dict, value) -> str:
    return cloud.format_value(spec, value, value_label)


# ---------------------------------------------------------------------- capabilities conhecidas

def A(attr, name, ptype="number", unit="", cmd=None, options=None, supported=None, icon="", log=False,
      min=None, max=None, step=None, sub=None, scale=None, power=False):
    """Um atributo de uma capability: como mostrar e, se cmd existir, como mudar."""
    return {k: v for k, v in dict(attr=attr, name=name, type=ptype, unit=unit, cmd=cmd, options=options,
                                   supported=supported, icon=icon, log=log, min=min, max=max, step=step,
                                   sub=sub, scale=scale, power=power).items() if v not in (None, "", False)}


_ONOFF = {"on": "on", "off": "off"}
_OPEN = {"open": "open", "closed": "close"}

CAPS: dict[str, list[dict]] = {
    "switch": [A("switch", "Ligado", "enum", cmd=_ONOFF, power=True)],
    "switchLevel": [A("level", "Brilho", "range", "%", cmd="setLevel", min=0, max=100, step=1)],
    "colorTemperature": [A("colorTemperature", "Temperatura de cor", "range", "K", cmd="setColorTemperature",
                           min=2000, max=6500, step=1)],
    "colorControl": [A("hue", "Cor (matiz)", "range", "%", cmd="setHue", min=0, max=100, step=1),
                     A("saturation", "Saturação", "range", "%", cmd="setSaturation", min=0, max=100, step=1)],
    "temperatureMeasurement": [A("temperature", "Temperatura")],
    "relativeHumidityMeasurement": [A("humidity", "Umidade", unit="%", icon="water")],
    "illuminanceMeasurement": [A("illuminance", "Luminosidade", unit="lx", icon="brightness")],
    "powerMeter": [A("power", "Potência", unit="W", icon="flash")],
    "energyMeter": [A("energy", "Energia", unit="kWh", icon="flash")],
    "voltageMeasurement": [A("voltage", "Tensão", unit="V", icon="flash")],
    "powerConsumptionReport": [A("powerConsumption", "Energia total", unit="kWh", icon="flash", sub="energy", scale=0.001)],
    "battery": [A("battery", "Bateria", unit="%", icon="battery")],
    "contactSensor": [A("contact", "Porta", "enum", icon="door", log=True)],
    "motionSensor": [A("motion", "Movimento", "enum", icon="motion")],
    "presenceSensor": [A("presence", "Presença", "enum", icon="account", log=True)],
    "waterSensor": [A("water", "Vazamento", "enum", icon="water", log=True)],
    "smokeDetector": [A("smoke", "Fumaça", "enum", icon="smoke", log=True)],
    "carbonMonoxideDetector": [A("carbonMonoxide", "Monóxido de carbono", "enum", icon="smoke", log=True)],
    "lock": [A("lock", "Fechadura", "enum", cmd={"locked": "lock", "unlocked": "unlock"}, icon="lock", log=True)],
    "doorControl": [A("door", "Porta", "enum", cmd=_OPEN, icon="door", log=True)],
    "garageDoorControl": [A("door", "Portão", "enum", cmd=_OPEN, icon="garage", log=True)],
    "valve": [A("valve", "Válvula", "enum", cmd=_OPEN, icon="valve", log=True)],
    "windowShade": [A("windowShade", "Persiana", "enum", cmd={"open": "open", "closed": "close", "paused": "pause"},
                      icon="shutter", log=True)],
    "windowShadeLevel": [A("shadeLevel", "Abertura", "range", "%", cmd="setShadeLevel", min=0, max=100, step=1)],
    "fanSpeed": [A("fanSpeed", "Velocidade", "number", cmd="setFanSpeed")],
    "thermostatCoolingSetpoint": [A("coolingSetpoint", "Temperatura desejada", "range", cmd="setCoolingSetpoint")],
    "thermostatHeatingSetpoint": [A("heatingSetpoint", "Aquecer até", "range", cmd="setHeatingSetpoint")],
    "thermostatMode": [A("thermostatMode", "Modo", "enum", cmd="setThermostatMode", supported="supportedThermostatModes", log=True)],
    "thermostatOperatingState": [A("thermostatOperatingState", "Funcionamento", "enum")],
    "thermostatFanMode": [A("thermostatFanMode", "Ventilação", "enum", cmd="setThermostatFanMode",
                            supported="supportedThermostatFanModes")],
    "airConditionerMode": [A("airConditionerMode", "Modo", "enum", cmd="setAirConditionerMode",
                             supported="supportedAcModes", log=True)],
    "airConditionerFanMode": [A("fanMode", "Ventilação", "enum", cmd="setFanMode", supported="supportedAcFanModes")],
    "fanOscillationMode": [A("fanOscillationMode", "Direção do vento", "enum", cmd="setFanOscillationMode",
                             supported="supportedFanOscillationModes")],
    "airQualitySensor": [A("airQuality", "Qualidade do ar", unit="CAQI")],
    "dustSensor": [A("dustLevel", "PM10", unit="μg/m³"), A("fineDustLevel", "PM2,5", unit="μg/m³")],
    "veryFineDustSensor": [A("veryFineDustLevel", "PM1", unit="μg/m³")],
    "carbonDioxideMeasurement": [A("carbonDioxide", "CO₂", unit="ppm")],
    "tvocMeasurement": [A("tvocLevel", "Compostos orgânicos (TVOC)", unit="ppm")],
    "washerOperatingState": [A("machineState", "Estado", "enum", cmd="setMachineState", log=True,
                               options=["run", "pause", "stop"]),
                             A("washerJobState", "Etapa", "enum", log=True)],
    "dryerOperatingState": [A("machineState", "Estado", "enum", cmd="setMachineState", log=True,
                              options=["run", "pause", "stop"]),
                            A("dryerJobState", "Etapa", "enum", log=True)],
    "dishwasherOperatingState": [A("machineState", "Estado", "enum", cmd="setMachineState", log=True,
                                   options=["run", "pause", "stop"]),
                                 A("dishwasherJobState", "Etapa", "enum", log=True)],
    "ovenOperatingState": [A("machineState", "Estado", "enum", log=True)],
    "washerMode": [A("washerMode", "Ciclo", "enum")],
    "dryerMode": [A("dryerMode", "Ciclo", "enum")],
    "refrigeration": [A("rapidCooling", "Resfriamento rápido", "enum", cmd="setRapidCooling", options=["on", "off"]),
                      A("rapidFreezing", "Congelamento rápido", "enum", cmd="setRapidFreezing", options=["on", "off"])],
    "audioVolume": [A("volume", "Volume", "range", "%", cmd="setVolume", min=0, max=100, step=1)],
    "audioMute": [A("mute", "Som", "enum", cmd={"muted": "mute", "unmuted": "unmute"})],
    "mediaInputSource": [A("inputSource", "Entrada", "enum", cmd="setInputSource", supported="supportedInputSources")],
    "mediaPlayback": [A("playbackStatus", "Reprodução", "enum",
                        cmd={"playing": "play", "paused": "pause", "stopped": "stop"})],
    "robotCleanerMovement": [A("robotCleanerMovement", "Movimento", "enum", cmd="setRobotCleanerMovement", log=True,
                               options=["cleaning", "pause", "homing"])],
    "robotCleanerCleaningMode": [A("robotCleanerCleaningMode", "Modo de limpeza", "enum",
                                   cmd="setRobotCleanerCleaningMode", options=["auto", "part", "repeat", "manual"])],
}

# Atributo com a faixa aceita, quando o aparelho informa
_RANGES = {"coolingSetpoint": "coolingSetpointRange", "heatingSetpoint": "heatingSetpointRange",
           "colorTemperature": "colorTemperatureRange"}

# Capabilities de estado de máquina: o MyHome calcula o tempo restante a partir de completionTime.
_MACHINES = ("washerOperatingState", "dryerOperatingState", "dishwasherOperatingState", "ovenOperatingState")


def _unit(raw_unit) -> str:
    return {"C": "°C", "F": "°F"}.get(raw_unit, raw_unit or "")


def _comp_name(comp: dict) -> str:
    cid = comp.get("id") or "main"
    return COMPONENTS.get(cid) or comp.get("label") or humanize(cid)


def _attr_status(status: dict, comp: str, cap: str, attr: str) -> dict:
    v = (((status.get("components") or {}).get(comp) or {}).get(cap) or {}).get(attr)
    return v if isinstance(v, dict) else {}


def categories(item: dict) -> list[str]:
    for comp in item.get("components") or []:
        if comp.get("id") == "main":
            return [c.get("name") for c in comp.get("categories") or [] if isinstance(c, dict) and c.get("name")]
    return []


def device_type(item: dict) -> tuple[str, str]:
    for cat in categories(item):
        if cat in CATEGORIES:
            return CATEGORIES[cat]
    return "Aparelho SmartThings", "appliance"


def parse_device(item: dict, status: dict | None = None) -> list[dict]:
    """Propriedades de um aparelho a partir da lista de capabilities (e do estado, para unidades e opções)."""
    status = status or {}
    out = []
    comps = [c for c in item.get("components") or [] if isinstance(c, dict)]
    many = len([c for c in comps if c.get("id") != "main" and c.get("capabilities")]) > 0
    for comp in comps:
        cid = comp.get("id") or "main"
        caps = [c.get("id") for c in comp.get("capabilities") or [] if isinstance(c, dict)]
        suffix = f" ({_comp_name(comp)})" if cid != "main" and many else ""
        for cap in caps:
            for a in CAPS.get(cap, []):
                st = _attr_status(status, cid, cap, a["attr"])
                spec = {"id": f"{cid}.{cap}.{a['attr']}", "component": cid, "capability": cap,
                        "attribute": a["attr"], "key": a["attr"], "name": a["name"] + suffix, "type": a["type"],
                        "readable": True, "writable": bool(a.get("cmd")), "unit": a.get("unit") or _unit(st.get("unit"))}
                for k in ("cmd", "icon", "log", "sub", "scale", "min", "max", "step"):
                    if k in a:
                        spec[k] = a[k]
                if a.get("power") and cid != "main":
                    spec.pop("power", None)
                elif a.get("power"):
                    spec["power"] = True
                if spec["type"] == "enum":
                    opts = a.get("options")
                    if a.get("supported"):
                        sup = _attr_status(status, cid, cap, a["supported"]).get("value")
                        opts = [o for o in sup if isinstance(o, (str, int))] if isinstance(sup, list) and sup else opts
                    if isinstance(a.get("cmd"), dict):
                        opts = list(a["cmd"])
                    if spec["writable"] and not opts:
                        spec["type"] = "string"  # sem lista de opções: o administrador digita o valor
                    else:
                        spec["options"] = opts or []
                rng_attr = _RANGES.get(a["attr"])
                if rng_attr:  # faixa informada pelo próprio aparelho (geladeira: 1 a 7 °C; ar: 16 a 30 °C)
                    rng = _attr_status(status, cid, cap, rng_attr).get("value")
                    if isinstance(rng, dict) and isinstance(rng.get("minimum"), (int, float)) \
                            and isinstance(rng.get("maximum"), (int, float)) and rng["maximum"] > rng["minimum"]:
                        step = rng.get("step") if isinstance(rng.get("step"), (int, float)) and rng["step"] > 0 else 1
                        spec.update(type="range", min=rng["minimum"], max=rng["maximum"], step=step)
                    elif a["attr"] != "colorTemperature":
                        spec["type"] = "number"  # sem faixa conhecida: número livre
                if a["attr"] in ("airConditionerMode", "thermostatMode"):
                    spec["labels"] = {"dry": "Desumidificar"}
                if spec["unit"] == "" and a["attr"] == "temperature":
                    spec["unit"] = "°C"
                if a["attr"] == "temperature":
                    spec["icon"] = "thermometer"
                out.append(spec)
            if cap in _MACHINES:
                out.append({"id": f"{cid}.{cap}.remaining", "component": cid, "capability": cap,
                            "attribute": "completionTime", "key": "remaining", "name": "Termina em" + suffix,
                            "type": "duration", "readable": True, "writable": False, "unit": "min",
                            "derived": "remaining", "icon": "timer"})
    return out


def _remaining(comp_status: dict, cap: str, now: datetime) -> int | None:
    st = (comp_status.get(cap) or {})
    state = (st.get("machineState") or {}).get("value")
    end = (st.get("completionTime") or {}).get("value")
    if state != "run":
        return 0
    try:
        when = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, round((when - now).total_seconds() / 60))


def parse_status(status: dict, specs: list[dict], now: datetime | None = None) -> dict:
    """Valores atuais por id de propriedade."""
    now = now or datetime.now(timezone.utc)
    comps = (status or {}).get("components") or {}
    out = {}
    for s in specs:
        comp = comps.get(s["component"]) or {}
        if s.get("derived") == "remaining":
            v = _remaining(comp, s["capability"], now)
            if v is not None:
                out[s["id"]] = v
            continue
        raw = ((comp.get(s["capability"]) or {}).get(s["attribute"]) or {})
        if "value" not in raw:
            continue
        v = raw["value"]
        if s.get("sub"):
            v = v.get(s["sub"]) if isinstance(v, dict) else None
        if s.get("scale") and isinstance(v, (int, float)) and not isinstance(v, bool):
            v = round(v * s["scale"], 3)
        if v is None:
            continue
        if s["type"] in ("number", "range") and isinstance(v, str):
            try:
                v = float(v)
            except ValueError:
                pass
        if isinstance(v, (dict, list)):
            continue
        out[s["id"]] = v
    return out


def power_spec(specs: list[dict]) -> dict | None:
    return next((s for s in specs if s.get("power")), None)


def is_light(item: dict, specs: list[dict]) -> bool:
    if "Light" in categories(item):
        return True
    caps = {s["capability"] for s in specs if s["component"] == "main"}
    return bool(caps & {"switchLevel", "colorTemperature", "colorControl"}) and "Switch" not in categories(item)


def commands(spec: dict, value) -> list[dict]:
    """Comando da API para gravar um valor já validado."""
    cmd = spec["cmd"]
    if isinstance(cmd, dict):
        name, args = cmd[str(value)], []
    else:
        name, args = cmd, [value]
    return [{"component": spec["component"], "capability": spec["capability"], "command": name, "arguments": args}]


# Prioridade dos valores no resumo do cartão
_STATE_KEYS = ("washerJobState", "dryerJobState", "dishwasherJobState", "machineState", "robotCleanerMovement",
               "lock", "door", "contact", "windowShade", "valve", "water", "smoke", "carbonMonoxide", "motion",
               "presence", "airConditionerMode", "thermostatMode", "playbackStatus")
_NUMBER_KEYS = ("remaining", "temperature", "coolingSetpoint", "shadeLevel", "humidity", "power", "illuminance",
                "volume", "fineDustLevel", "battery")
_QUIET = {"none", "stop", "ready", "idle"}


def status(specs: list[dict], values: dict, power: dict | None, on: bool, light: bool = False) -> str:
    """Resumo para o cartão: "Acesa · 60%", "Em funcionamento · 35 min", "Fechado · 23°C"."""
    parts = []
    by_key: dict[str, dict] = {}
    for s in sorted(specs, key=lambda s: s["component"] != "main"):
        by_key.setdefault(s["key"], s)
    if power:
        if not on:
            return "Apagada" if light else "Desligado"
        parts.append("Acesa" if light else "Ligado")
        lvl = by_key.get("level")
        if light and lvl and isinstance(values.get(lvl["id"]), (int, float)):
            parts.append(f"{values[lvl['id']]:g}%")
            return " · ".join(parts)
    for key in _STATE_KEYS:
        s = by_key.get(key)
        v = values.get(s["id"]) if s else None
        if v in (None, "") or (key.endswith("JobState") and v in _QUIET):
            continue
        parts.append(format_value(s, v))
        break
    for key in _NUMBER_KEYS:
        s = by_key.get(key)
        v = values.get(s["id"]) if s else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and (key != "remaining" or v > 0):
            parts.append(format_value(s, v))
            break
    return " · ".join(parts) or "—"


LOG_KEYS: set[str] = set()  # o SmartThings marca no próprio spec ("log") o que vai para o diário
POWER_ON, POWER_OFF = "on", "off"

_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")


def valid_id(device_id: str) -> bool:
    return bool(_SAFE_ID.match(device_id or ""))
