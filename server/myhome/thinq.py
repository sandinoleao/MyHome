"""LG ThinQ: API oficial ThinQ Connect (token pessoal) e leitura genérica dos perfis dos aparelhos.

Cada aparelho LG descreve as próprias propriedades num "perfil" (GET /devices/<id>/profile): o recurso
(ex.: airConJobMode), a chave (currentJobMode), o tipo (enum, range, boolean...), se é de leitura e/ou
escrita e os valores aceitos. O MyHome lê o perfil e monta medidas e controles a partir dele, como a
integração do Home Assistant, sem precisar de código específico para cada modelo.

Formato da API: https://smartsolution.developer.lge.com/en/apiManage/thinq_connect
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
import uuid

# Chave fixa da API ThinQ Connect (pública, a mesma da biblioteca oficial da LG).
API_KEY = "v6GFvkweNo7DK7yD3ylIZ9w52aKBU0eJ7wLXkSR3"
PAT_URL = "https://connect-pat.lgthinq.com"

# Região do servidor por país (o resto do mundo usa "eic").
_AIC = {"AG", "AR", "AW", "BB", "BO", "BR", "BS", "BZ", "CA", "CL", "CO", "CR", "CU", "DM", "DO", "EC", "GD", "GT",
        "GY", "HN", "HT", "JM", "KN", "LC", "MX", "NI", "PA", "PE", "PR", "PY", "SR", "SV", "TT", "US", "UY", "VC", "VE"}
_KIC = {"AU", "BD", "CN", "HK", "ID", "IN", "JP", "KH", "KR", "LA", "LK", "MM", "MY", "NP", "NZ", "PH", "SG", "TH",
        "TW", "VN"}

ERRORS = {
    "1103": "token inválido ou expirado", "1218": "token inválido ou expirado", "1302": "token não encontrado",
    "1306": "limite de chamadas à API da LG atingido; tente mais tarde", "1307": "país não atendido",
    "1222": "aparelho desconectado da internet", "2301": "ative o controle remoto no próprio aparelho",
    "2302": "o aparelho não aceita esse comando no estado atual", "2303": "o aparelho está com erro",
    "2304": "o aparelho está desligado", "2305": "não disponível neste modo", "1308": "sem permissão de controle",
    "2207": "comando inválido", "2208": "o aparelho não executou o comando", "2209": "o aparelho demorou a responder",
}


def region(country: str) -> str:
    c = (country or "").upper()
    return "aic" if c in _AIC else "kic" if c in _KIC else "eic"


class ThinQError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(ERRORS.get(code) or message or f"erro {code}")


def _urllib_http(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class ThinQApi:
    """Cliente síncrono da ThinQ Connect. http(method, url, headers, body) -> (status, corpo) substitui a rede nos testes."""

    def __init__(self, token: str, country: str, client_id: str, http=None):
        self.token = token
        self.country = (country or "BR").upper()
        self.client_id = client_id
        self.base = f"https://api-{region(self.country)}.lgthinq.com"
        self._http = http or _urllib_http

    def request(self, method: str, path: str, body: dict | None = None, extra: dict | None = None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "x-country": self.country,
            "x-message-id": base64.urlsafe_b64encode(uuid.uuid4().bytes)[:-2].decode(),
            "x-client-id": self.client_id,
            "x-api-key": API_KEY,
            "x-service-phase": "OP",
            "Content-Type": "application/json",
            **(extra or {}),
        }
        data = json.dumps(body).encode() if body is not None else None
        status, raw = self._http(method, f"{self.base}/{path}", headers, data)
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            payload = {}
        if 200 <= status < 300:
            return payload.get("response") if isinstance(payload, dict) else payload
        err = payload.get("error", {}) if isinstance(payload, dict) else {}
        raise ThinQError(str(err.get("code", status)), str(err.get("message", f"HTTP {status}")))

    def devices(self) -> list[dict]:
        return self.request("GET", "devices") or []

    def profile(self, device_id: str) -> dict:
        return self.request("GET", f"devices/{device_id}/profile") or {}

    def state(self, device_id: str):
        return self.request("GET", f"devices/{device_id}/state") or {}

    def control(self, device_id: str, payload: dict):
        return self.request("POST", f"devices/{device_id}/control", payload, {"x-conditional-control": "true"})


# ---------------------------------------------------------------------- nomes em português

DEVICE_TYPES = {
    "DEVICE_AIR_CONDITIONER": ("Ar-condicionado", "air-conditioner"),
    "DEVICE_AIR_PURIFIER": ("Purificador de ar", "air-purifier"),
    "DEVICE_AIR_PURIFIER_FAN": ("Purificador com ventilador", "air-purifier"),
    "DEVICE_WASHER": ("Lavadora", "washer"), "DEVICE_WASHTOWER_WASHER": ("Lavadora", "washer"),
    "DEVICE_WASHCOMBO_MAIN": ("Lava e seca", "washer"), "DEVICE_WASHCOMBO_MINI": ("Lavadora mini", "washer"),
    "DEVICE_WASHTOWER": ("WashTower", "washer"),
    "DEVICE_DRYER": ("Secadora", "dryer"), "DEVICE_WASHTOWER_DRYER": ("Secadora", "dryer"),
    "DEVICE_REFRIGERATOR": ("Geladeira", "fridge"), "DEVICE_KIMCHI_REFRIGERATOR": ("Refrigerador", "fridge"),
    "DEVICE_WINE_CELLAR": ("Adega", "fridge"),
    "DEVICE_DISH_WASHER": ("Lava-louças", "dishwasher"),
    "DEVICE_ROBOT_CLEANER": ("Robô aspirador", "robot-vacuum"), "DEVICE_STICK_CLEANER": ("Aspirador", "robot-vacuum"),
    "DEVICE_OVEN": ("Forno", "stove"), "DEVICE_COOKTOP": ("Cooktop", "stove"), "DEVICE_HOOD": ("Coifa", "fan"),
    "DEVICE_MICROWAVE_OVEN": ("Micro-ondas", "microwave"),
    "DEVICE_DEHUMIDIFIER": ("Desumidificador", "humidifier"), "DEVICE_HUMIDIFIER": ("Umidificador", "humidifier"),
    "DEVICE_CEILING_FAN": ("Ventilador de teto", "ceiling-fan"), "DEVICE_VENTILATOR": ("Ventilação", "fan"),
    "DEVICE_WATER_HEATER": ("Aquecedor de água", "water-boiler"), "DEVICE_SYSTEM_BOILER": ("Caldeira", "water-boiler"),
    "DEVICE_WATER_PURIFIER": ("Purificador de água", "water"), "DEVICE_STYLER": ("Styler", "hanger"),
    "DEVICE_SHOE_CARE": ("Cuidado de calçados", "appliance"), "DEVICE_PLANT_CULTIVATOR": ("Cultivador", "appliance"),
    "DEVICE_HOME_BREW": ("Cervejeira", "appliance"),
}

NAMES = {
    "currentState": "Estado", "operationMode": "Operação", "currentJobMode": "Modo",
    "airConOperationMode": "Ligado", "airPurifierOperationMode": "Ligado", "airFanOperationMode": "Ligado",
    "dehumidifierOperationMode": "Ligado", "humidifierOperationMode": "Ligado", "ceilingfanOperationMode": "Ligado",
    "boilerOperationMode": "Ligado", "hoodOperationMode": "Operação", "ventOperationMode": "Operação",
    "washerOperationMode": "Operação", "dryerOperationMode": "Operação", "dishWasherOperationMode": "Operação",
    "stylerOperationMode": "Operação", "ovenOperationMode": "Operação", "cleanOperationMode": "Operação",
    "waterHeaterOperationMode": "Operação", "airCleanOperationMode": "Purificação",
    "currentTemperature": "Temperatura", "targetTemperature": "Temperatura desejada",
    "currentTemperatureC": "Temperatura", "targetTemperatureC": "Temperatura desejada",
    "coolTargetTemperatureC": "Temperatura (frio)", "heatTargetTemperatureC": "Temperatura (calor)",
    "autoTargetTemperatureC": "Temperatura (automático)", "minTargetTemperatureC": "Mínima", "maxTargetTemperatureC": "Máxima",
    "humidity": "Umidade", "currentHumidity": "Umidade", "targetHumidity": "Umidade desejada",
    "windStrength": "Ventilação", "windStep": "Ventilação", "windVolume": "Volume de ar", "fanSpeed": "Velocidade",
    "rotateUpDown": "Oscilar na vertical", "rotateLeftRight": "Oscilar na horizontal", "windAngle": "Ângulo do vento",
    "remoteControlEnabled": "Controle remoto", "doorState": "Porta", "error": "Erro",
    "remain": "Tempo restante", "total": "Duração", "running": "Em funcionamento há", "relativeToStart": "Começa em",
    "relativeToStop": "Termina em", "absoluteToStart": "Início às", "absoluteToStop": "Fim às", "timer": "Timer",
    "cycleCount": "Ciclos", "powerSaveEnabled": "Economia de energia", "ecoFriendlyMode": "Modo eco",
    "sabbathMode": "Modo Sabbath", "rapidFreeze": "Congelamento rápido", "expressMode": "Modo expresso",
    "expressFridge": "Refrigeração expressa", "freshAirFilter": "Filtro de ar", "waterFilterState": "Filtro de água",
    "freshAirFilterRemainPercent": "Filtro de ar restante", "filterRemainPercent": "Filtro restante",
    "waterFilter1RemainPercent": "Filtro de água restante", "usedTime": "Uso do filtro", "filterLifetime": "Vida do filtro",
    "totalPollution": "Qualidade do ar", "totalPollutionLevel": "Qualidade do ar", "pm1": "PM1", "pm2": "PM2,5",
    "pm10": "PM10", "odor": "Odor", "odorLevel": "Odor", "monitoringEnabled": "Monitoramento",
    "sleepMode": "Modo noturno", "lightStatus": "Luz", "lampBrightness": "Brilho da luz", "brightness": "Brilho",
    "displayLight": "Visor", "light": "Luz", "batteryLevel": "Bateria", "battery": "Bateria", "level": "Nível",
    "percent": "Porcentagem", "powerLevel": "Potência", "detergentSetting": "Detergente", "courseName": "Programa",
    "currentDishWashingCourse": "Programa", "rinseLevel": "Enxágue", "warmMode": "Água quente",
    "hotWaterMode": "Água quente", "personalizationMode": "Personalização", "cookMode": "Modo de cozimento",
    "lightBrightness": "Brilho", "twoSetEnabled": "Duas temperaturas", "mode": "Modo", "type": "Tipo",
}

LOCATIONS = {
    "FRIDGE": "Geladeira", "FREEZER": "Freezer", "CONVERTIBLE": "Conversível", "MAIN": "Principal",
    "WASHER": "Lavadora", "DRYER": "Secadora", "MINI": "Mini", "UPPER": "Superior", "LOWER": "Inferior",
    "MIDDLE": "Meio", "LEFT": "Esquerda", "RIGHT": "Direita", "CENTER": "Centro", "OVEN": "Forno",
    "CENTER_FRONT": "Centro (frente)", "CENTER_REAR": "Centro (trás)", "LEFT_FRONT": "Esquerda (frente)",
    "LEFT_REAR": "Esquerda (trás)", "RIGHT_FRONT": "Direita (frente)", "RIGHT_REAR": "Direita (trás)",
}

VALUES = {
    "POWER_ON": "Ligado", "POWER_OFF": "Desligado", "ON": "Ligado", "OFF": "Desligado", "START": "Iniciar",
    "STOP": "Parar", "WAKE_UP": "Despertar", "PAUSE": "Pausado", "RESUME": "Retomar",
    "COOL": "Refrigerar", "HEAT": "Aquecer", "AIR_DRY": "Desumidificar", "FAN": "Ventilar", "AUTO": "Automático",
    "AIR_CLEAN": "Purificar", "ENERGY_SAVING": "Economia", "CLEAN": "Limpar", "SLEEP": "Dormir",
    "LOW": "Baixa", "MID": "Média", "MEDIUM": "Média", "HIGH": "Alta", "POWER": "Turbo", "SLOW": "Lenta",
    "NATURE": "Natural", "TURBO": "Turbo", "SILENT": "Silencioso", "WEAK": "Fraco", "STRONG": "Forte",
    "INITIAL": "Em espera", "STANDBY": "Em espera", "RUNNING": "Em funcionamento", "END": "Fim", "ERROR": "Erro",
    "DETECTING": "Detectando", "RESERVED": "Agendado", "RINSING": "Enxaguando", "SPINNING": "Centrifugando",
    "DRYING": "Secando", "COOLING": "Resfriando", "WASHING": "Lavando", "SOAKING": "De molho",
    "PREWASH": "Pré-lavagem", "STEAM_SOFTENING": "Vapor", "COOL_DOWN": "Resfriando", "REFRESHING": "Refrescando",
    "SANITIZING": "Higienizando", "STEAMING": "Vapor", "PREHEATING": "Pré-aquecendo", "COOKING": "Cozinhando",
    "CHARGING": "Carregando", "HOMING": "Voltando para a base", "WORKING": "Limpando", "SLEEPING": "Dormindo",
    "OPEN": "Aberta", "CLOSE": "Fechada", "CLOSED": "Fechada", "GOOD": "Bom", "NORMAL": "Normal", "BAD": "Ruim",
    "VERY_BAD": "Muito ruim", "INVALID": "—", "REPLACE": "Trocar", "C": "°C", "F": "°F",
    "TRUE": "Sim", "FALSE": "Não", "ENABLE": "Ativado", "DISABLE": "Desativado",
}

_TEMP = re.compile(r"[Tt]emperature(C)?$")


def humanize(key: str) -> str:
    """camelCase/UPPER_CASE -> texto ("freshAirFilter" -> "Fresh air filter")."""
    if key.isupper() or "_" in key:
        words = key.lower().split("_")
    else:
        words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).lower().split()
    text = " ".join(w for w in words if w)
    return text[:1].upper() + text[1:]


def value_label(value) -> str:
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if isinstance(value, str):
        return VALUES.get(value, humanize(value) if value else "—")
    if value is None:
        return "—"
    return str(value)


def prop_name(key: str, location: str | None) -> str:
    name = NAMES.get(key) or humanize(key)
    return f"{name} ({LOCATIONS.get(location, humanize(location))})" if location else name


def prop_unit(key: str, spec_unit: str | None) -> str:
    if _TEMP.search(key):
        return "°C"
    if key.endswith("Percent") or key in ("humidity", "currentHumidity", "targetHumidity", "batteryLevel"):
        return "%"
    if key in ("remain", "total", "running", "relativeToStart", "relativeToStop", "timer"):
        return "min"
    unit = (spec_unit or "").strip()
    return {"C": "°C", "F": "°F", "MINUTE": "min", "HOUR": "h", "PERCENT": "%"}.get(unit.upper(), unit)


# ---------------------------------------------------------------------- perfil e estado

def _groups(container, location: str | None = None):
    """(recurso, local, propriedades) de um "property" do perfil ou de um estado (dicionário ou lista por local)."""
    if isinstance(container, list):
        for item in container:
            if isinstance(item, dict):
                loc = item.get("locationName") or (item.get("location") or {}).get("locationName")
                yield from _groups({k: v for k, v in item.items() if k not in ("location", "locationName")}, loc)
        return
    if not isinstance(container, dict):
        return
    for resource, props in container.items():
        if isinstance(props, dict):
            yield resource, location, props
        elif isinstance(props, list):
            for item in props:
                if isinstance(item, dict):
                    loc = item.get("locationName") or location
                    yield resource, loc, {k: v for k, v in item.items() if k != "locationName"}


def prop_id(resource: str, location: str | None, key: str) -> str:
    return f"{resource}@{location}.{key}" if location else f"{resource}.{key}"


_SKIP = {"unit", "locationName", "location"}
_PAIR = re.compile(r"^(.*?)(Hour|Minute|Second)(.*)$")


def _pair_base(key: str) -> str | None:
    """"remainHour" -> "remain"; "relativeMinuteToStart" -> "relativeToStart"."""
    m = _PAIR.match(key)
    return (m.group(1) + m.group(3)) if m and m.group(1) else None


def parse_profile(profile: dict) -> list[dict]:
    """Lista de propriedades: {id, resource, location, key, name, type, readable, writable, unit, options, min, max, step}."""
    out = []
    for resource, location, props in _groups(profile.get("property") or {}):
        keys = set(props)
        bases: dict[str, list[str]] = {}
        for key in keys:
            b = _pair_base(key)
            if b:
                bases.setdefault(b, []).append(key)
        paired = {k for ks in bases.values() if len(ks) > 1 for k in ks}
        pairs: dict[str, list[str]] = {}
        for key, spec in props.items():
            if key in _SKIP:
                continue
            if key.endswith("F") and _TEMP.search(key[:-1] + "C") and key[:-1] + "C" in keys:
                continue  # a mesma temperatura em Fahrenheit
            if key in paired:
                pairs.setdefault(_pair_base(key), []).append(key)
                continue
            out.append(_spec(resource, location, key, spec))
        for base, parts in pairs.items():  # remainHour + remainMinute -> "Tempo restante" em minutos
            out.append({"id": prop_id(resource, location, base), "resource": resource, "location": location,
                        "key": base, "name": prop_name(base, location), "type": "duration", "readable": True,
                        "writable": False, "unit": "" if base.startswith("absolute") else "min",
                        "clock": base.startswith("absolute"), "parts": sorted(parts)})
    # com um local só (ex.: MAIN da lavadora), o nome do local não ajuda: fica só o nome da propriedade
    locations = {o["location"] for o in out if o["location"]}
    if len(locations) == 1:
        for o in out:
            if o["location"]:
                o["name"] = prop_name(o["key"], None)
    if isinstance(profile.get("error"), list) and profile["error"]:
        out.append({"id": "error", "resource": "", "location": None, "key": "error", "name": "Erro", "type": "enum",
                    "readable": True, "writable": False, "unit": "", "options": profile["error"]})
    return out


def _spec(resource: str, location: str | None, key: str, spec) -> dict:
    base = {"id": prop_id(resource, location, key), "resource": resource, "location": location, "key": key,
            "name": prop_name(key, location)}
    if not isinstance(spec, dict):
        return {**base, "type": "string", "readable": True, "writable": False, "unit": ""}
    mode = spec.get("mode") or ["r"]
    ptype = spec.get("type") or "string"
    values = spec.get("value") or {}
    item = {**base, "type": ptype, "readable": "r" in mode, "writable": "w" in mode,
            "unit": prop_unit(key, spec.get("unit"))}
    if ptype == "enum":
        opts = values.get("w") if item["writable"] and values.get("w") else values.get("r")
        item["options"] = [o for o in (opts or []) if isinstance(o, (str, int, float, bool))]
    elif ptype == "range":
        rng = values.get("w") if item["writable"] and isinstance(values.get("w"), dict) else values.get("r")
        if isinstance(rng, dict):
            item.update(min=rng.get("min"), max=rng.get("max"), step=rng.get("step") or 1)
    elif ptype == "boolean":
        item["options"] = [True, False]
    return item


def parse_state(state, specs: list[dict]) -> dict:
    """Valores atuais por id de propriedade (inclusive os tempos juntados em minutos)."""
    raw: dict[str, object] = {}
    for resource, location, props in _groups(state):
        for key, value in props.items():
            raw[prop_id(resource, location, key)] = value
    if isinstance(state, dict) and "error" in state:
        raw["error"] = state["error"]
    out = {}
    for s in specs:
        if s["type"] == "duration":
            total, found = 0.0, False
            for part in s["parts"]:
                v = raw.get(prop_id(s["resource"], s["location"], part))
                if isinstance(v, (int, float)):
                    found = True
                    total += v * (60 if part.endswith("Hour") else 1 / 60 if part.endswith("Second") else 1)
            if found:
                out[s["id"]] = round(total)
        elif s["id"] in raw:
            out[s["id"]] = raw[s["id"]]
    return out


def power_spec(specs: list[dict]) -> dict | None:
    """A propriedade que liga e desliga o aparelho (enum gravável com POWER_ON e POWER_OFF), se houver."""
    for s in specs:
        if s["writable"] and s["type"] == "enum" and {"POWER_ON", "POWER_OFF"} <= set(s.get("options") or []):
            return s
    return None


def is_numeric(spec: dict, value) -> bool:
    return spec["type"] in ("range", "number", "duration") and not spec.get("clock") and isinstance(value, (int, float)) and not isinstance(value, bool)


def check_value(spec: dict, value):
    """Valida e converte um valor para mandar ao aparelho. Devolve o valor ou levanta ValueError."""
    if not spec.get("writable"):
        raise ValueError("propriedade só de leitura")
    t = spec["type"]
    if t == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "on", "sim"):
            return True
        if str(value).lower() in ("false", "0", "off", "nao", "não"):
            return False
        raise ValueError("valor deve ser verdadeiro ou falso")
    if t == "enum":
        opts = spec.get("options") or []
        if value in opts:
            return value
        for o in opts:
            if str(o) == str(value):
                return o
        raise ValueError("valor fora das opções")
    if t == "range":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError("valor numérico inválido") from None
        lo, hi, step = spec.get("min"), spec.get("max"), spec.get("step") or 1
        if lo is not None and v < lo or hi is not None and v > hi:
            raise ValueError(f"valor fora da faixa ({lo} a {hi})")
        if lo is not None and abs(((v - lo) / step) - round((v - lo) / step)) > 1e-6:
            raise ValueError(f"valor deve andar de {step} em {step}")
        return int(v) if v == int(v) else v
    if t == "number":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError("valor numérico inválido") from None
        return int(v) if v == int(v) else v
    if t == "string":
        return str(value)
    raise ValueError("tipo de propriedade não suportado")


def control_payload(spec: dict, value) -> dict:
    inner = {spec["key"]: value}
    if spec.get("location"):
        inner = {"locationName": spec["location"], **inner}
    return {spec["resource"]: inner}


def format_value(spec: dict, value) -> str:
    if value is None:
        return "—"
    if spec["type"] == "duration" and isinstance(value, (int, float)):
        h, m = divmod(int(value), 60)
        if spec.get("clock"):
            return f"{h % 24:02d}:{m:02d}"
        return f"{h} h {m:02d} min" if h else f"{m} min"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text = f"{value:g}".replace(".", ",")
        unit = spec.get("unit") or ""
        return f"{text}{unit}" if unit in ("°C", "°F", "%") else f"{text} {unit}".strip()
    return value_label(value)
