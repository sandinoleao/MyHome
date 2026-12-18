import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from myhome import scheduler
from myhome import tasmota as tm
from myhome.app import create_app

# Mensagens reais de um Sonoff Basic (1 relé), de uma lâmpada RGBCW e de uma tomada com medidor.
DISCOVERY_PLUG = {
    "ip": "192.168.1.60", "dn": "Tomada TV", "fn": ["Tomada TV", None, None, None, None, None, None, None],
    "hn": "tomada-tv-1234", "mac": "A4CF12345678", "md": "Sonoff Pow R2", "ty": 0, "if": 0,
    "ofln": "Offline", "onln": "Online", "state": ["OFF", "ON", "TOGGLE", "HOLD"], "sw": "14.3.0",
    "t": "tomada_tv", "ft": "%prefix%/%topic%/", "tp": ["cmnd", "stat", "tele"],
    "rl": [1, 0, 0, 0, 0, 0, 0, 0], "swc": [-1] * 8, "swn": [None] * 8, "btn": [0] * 8,
    "so": {"4": 0, "11": 0, "13": 0, "17": 0, "20": 0, "30": 0, "68": 0, "73": 0, "82": 0, "114": 0, "117": 0},
    "lk": 0, "lt_st": 0, "sho": [0, 0, 0, 0], "sht": [[0, 0, 0]] * 4, "ver": 1,
}
DISCOVERY_BULB = {**DISCOVERY_PLUG, "ip": "192.168.1.61", "dn": "Luz da sala", "fn": ["Luz da sala"] + [None] * 7,
                  "mac": "A4CF12340001", "md": "Generic", "t": "luz_sala", "rl": [2, 0, 0, 0, 0, 0, 0, 0], "lt_st": 5}
SENSOR_PLUG = {"Time": "2026-12-17T10:00:00", "ENERGY": {
    "TotalStartTime": "2026-01-01T00:00:00", "Total": 120.5, "Yesterday": 1.2, "Today": 0.8,
    "Period": 3, "Power": 45, "ApparentPower": 50, "ReactivePower": 20, "Factor": 0.9, "Voltage": 127, "Current": 0.39}}
STATE_BULB = {"Time": "2026-12-17T10:00:00", "Uptime": "0T01:02:03", "UptimeSec": 3723, "POWER": "ON",
              "Dimmer": 60, "Color": "153,102,0,0,0", "HSBColor": "40,100,60", "White": 0, "CT": 300,
              "Channel": [60, 40, 0, 0, 0], "Scheme": 0, "Fade": "OFF", "Speed": 1, "LedTable": "ON",
              "Wifi": {"AP": 1, "SSId": "Casa", "BSSId": "AA:BB:CC:DD:EE:FF", "Channel": 6, "Mode": "11n", "RSSI": 82, "Signal": -59}}


@pytest.fixture
def sent():
    return []


@pytest.fixture
def app(tmp_path, sent):
    return create_app({"DATABASE": str(tmp_path / "t.db"), "INITIAL_USER": "ana", "INITIAL_PASSWORD": "segredo123",
                       "TIMEZONE": "America/Sao_Paulo", "START_HUB": False,
                       "MQTT_PUBLISH": lambda topic, payload: sent.append((topic, payload))})


@pytest.fixture
def hub(app):
    return app.extensions["myhome_hub"]


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def login(client, user="ana", pw="segredo123"):
    return client.post("/login", data={"username": user, "password": pw, "csrf": csrf(client, "/login")})


def api_key(client, user="ana", pw="segredo123"):
    r = client.post("/api/login", json={"username": user, "password": pw, "device_name": "Pixel"})
    assert r.status_code == 200, r.get_json()
    return {"Authorization": f"Bearer {r.get_json()['key']}"}


def feed_plug(hub):
    hub.handle("tasmota/discovery/A4CF12345678/config", json.dumps(DISCOVERY_PLUG))
    hub.handle("tele/tomada_tv/LWT", b"Online")
    hub.handle("tele/tomada_tv/STATE", json.dumps({"POWER": "OFF", "Wifi": {"RSSI": 70, "Signal": -65, "SSId": "Casa"}}))
    hub.handle("tele/tomada_tv/SENSOR", json.dumps(SENSOR_PLUG))
    return hub.by_topic["tomada_tv"]


def feed_bulb(hub):
    hub.handle("tasmota/discovery/A4CF12340001/config", json.dumps(DISCOVERY_BULB))
    hub.handle("tele/luz_sala/LWT", "Online")
    hub.handle("tele/luz_sala/STATE", json.dumps(STATE_BULB))
    return hub.by_topic["luz_sala"]


# ---------------------------------------------------------------------- interpretação

def test_parse_discovery():
    info = tm.parse_discovery(DISCOVERY_BULB)
    assert info["topic"] == "luz_sala"
    assert info["relays"] == [{"index": 1, "type": "light", "name": "Luz da sala"}]
    assert info["light"] == ["dimmer", "color", "ct"]
    assert info["mac"] == "A4CF12340001"


def test_color_and_power_parsing():
    assert tm.color_to_hex("153,102,0,0,0") == "996600"
    assert tm.color_to_hex("FF800000") == "FF8000"
    assert tm.color_to_hex("#00ff00") == "00FF00"
    assert tm.power_states({"POWER": "on", "POWER2": "OFF", "Dimmer": 3}) == {1: "ON", 2: "OFF"}


def test_flatten_sensors():
    flat = tm.flatten_sensors({"Time": "x", "AM2301": {"Temperature": 23.4, "Humidity": 60.1, "DewPoint": 15.2},
                               "ENERGY": {"Power": [10, 20], "Voltage": [127, 128], "Total": 3.5}, "TempUnit": "C"})
    assert flat == {"AM2301.Temperature": 23.4, "AM2301.Humidity": 60.1, "AM2301.DewPoint": 15.2,
                    "ENERGY.Power": 30.0, "ENERGY.Voltage": 127.0, "ENERGY.Total": 3.5}


def test_custom_fulltopic():
    assert tm.topic_pattern("casa/%topic%/%prefix%/", "sala", "cmnd") == "casa/sala/cmnd/"
    assert tm.topic_pattern("", "sala", "stat") == "stat/sala/"


def test_command_permissions():
    assert tm.command_allowed("POWER1", "ON", False)
    assert tm.command_allowed("Dimmer", "50", False)
    assert tm.command_allowed("Color", "#FF8000", False)
    assert not tm.command_allowed("Reset", "1", False)
    assert not tm.command_allowed("Backlog", "Power ON", False)
    assert tm.command_allowed("Backlog", "Power ON; Delay 10", True)
    assert not tm.command_allowed("POWER1", "ON\nReset 1", True)


# ---------------------------------------------------------------------- hub

def test_discovery_state_and_sensors(hub, sent):
    dev_id = feed_plug(hub)
    dev = hub.get_public(dev_id)
    assert dev["name"] == "Tomada TV"
    assert dev["online"] is True
    assert dev["kind"] == "switch"
    assert dev["ip"] == "192.168.1.60"
    assert dev["firmware"] == "14.3.0"
    assert dev["relays"] == [{"index": 1, "type": "relay", "name": "Tomada TV", "state": "OFF"}]
    assert dev["energy"]["power"] == 45
    assert dev["energy"]["today"] == 0.8
    assert dev["wifi"]["rssi"] == 70
    # Mudança de estado por stat/POWER vai para o diário e o histórico
    hub.handle("stat/tomada_tv/POWER", b"ON")
    assert hub.get_public(dev_id)["relays"][0]["state"] == "ON"
    texts = [r["text"] for r in hub.conn.execute("SELECT text FROM logbook ORDER BY id")]
    assert "Tomada TV ligou" in texts
    keys = {r["key"] for r in hub.conn.execute("SELECT key FROM history WHERE device_id = ?", (dev_id,))}
    assert {"POWER1", "ENERGY.Power", "ENERGY.Today", "ENERGY.Total"} <= keys


def test_light_state(hub):
    dev_id = feed_bulb(hub)
    dev = hub.get_public(dev_id)
    assert dev["kind"] == "light"
    assert dev["light"]["dimmer"] == 60
    assert dev["light"]["color"] == "996600"
    assert dev["light"]["ct"] == 300
    assert dev["light"]["caps"] == ["dimmer", "color", "ct"]
    hub.handle("stat/luz_sala/RESULT", json.dumps({"POWER": "ON", "Dimmer": 20}))
    assert hub.get_public(dev_id)["light"]["dimmer"] == 20


def test_device_without_discovery_is_created_from_status(hub, sent):
    # Mensagem de sensor de um aparelho desconhecido: o MyHome pede Status 0
    hub.handle("tele/quarto/SENSOR", json.dumps({"AM2301": {"Temperature": 21.5, "Humidity": 55}}))
    assert ("cmnd/quarto/STATUS", "0") in sent
    assert "quarto" not in hub.by_topic
    status0 = {"Status": {"Module": 1, "DeviceName": "Quarto", "FriendlyName": ["Abajur", "Ventilador"], "Topic": "quarto"},
               "StatusFWR": {"Version": "13.2.0(tasmota)"},
               "StatusNET": {"Hostname": "quarto", "IPAddress": "192.168.1.70", "Mac": "AA:BB:CC:00:11:22"},
               "StatusSNS": {"Time": "x", "AM2301": {"Temperature": 21.5, "Humidity": 55}, "TempUnit": "C"},
               "StatusSTS": {"POWER1": "ON", "POWER2": "OFF"}}
    hub.handle("stat/quarto/STATUS0", json.dumps(status0))
    dev = hub.get_public(hub.by_topic["quarto"])
    assert dev["name"] == "Quarto"
    assert [(r["index"], r["name"], r["state"]) for r in dev["relays"]] == [(1, "Abajur", "ON"), (2, "Ventilador", "OFF")]
    assert {s["key"] for s in dev["sensors"]} == {"AM2301.Temperature", "AM2301.Humidity"}
    assert dev["ip"] == "192.168.1.70"


def test_offline_lwt(hub):
    dev_id = feed_plug(hub)
    hub.handle("tele/tomada_tv/LWT", "Offline")
    assert hub.get_public(dev_id)["online"] is False
    # LWT Offline de aparelho desconhecido não cria nada
    hub.handle("tele/fantasma/LWT", "Offline")
    assert "fantasma" not in hub.by_topic


def test_garbage_does_not_break(hub):
    hub.handle("tele/x/STATE", b"\xff\xfe nao json")
    hub.handle("tasmota/discovery/zz/config", "{quebrado")
    hub.handle("stat/x", "ON")


def test_http_device(app, tmp_path):
    calls = []

    def fake_get(url):
        calls.append(url)
        if "Status+0" in url or "Status%200" in url:
            return json.dumps({"Status": {"DeviceName": "Varanda", "FriendlyName": ["Varanda"], "Topic": "tasmota_x"},
                               "StatusSTS": {"POWER": "OFF"}, "StatusSNS": {"DS18B20": {"Temperature": 25.0}}}).encode()
        return b'{"POWER":"ON"}'

    app2 = create_app({"DATABASE": str(tmp_path / "h.db"), "INITIAL_PASSWORD": "segredo123", "START_HUB": False,
                       "HTTP_GET": fake_get})
    hub = app2.extensions["myhome_hub"]
    dev = hub.add_http("192.168.1.80", "admin", "pw")
    pub = hub.get_public(dev["id"])
    assert pub["online"] and pub["name"] == "Varanda" and pub["relays"][0]["state"] == "OFF"
    assert "user=admin" in calls[0] and "password=pw" in calls[0]
    ok, err = hub.send(dev["id"], "POWER1", "ON", who="ana")
    assert ok, err
    assert hub.get_public(dev["id"])["relays"][0]["state"] == "ON"


# ---------------------------------------------------------------------- páginas e API

def test_relay_type_setoption30_and_choice(client, hub):
    # SetOption30 1: relé comum tratado como luz (como no Home Assistant)
    basic = {**DISCOVERY_PLUG, "dn": "Abajur", "fn": ["Abajur"] + [None] * 7, "t": "abajur", "mac": "A4CF12340099",
             "so": {**DISCOVERY_PLUG["so"], "30": 1}}
    hub.handle("tasmota/discovery/A4CF12340099/config", json.dumps(basic))
    lamp = hub.get_public(hub.by_topic["abajur"])
    assert lamp["kind"] == "light" and lamp["relays"][0]["type"] == "light" and lamp["light"] is None
    plug_id = feed_plug(hub)
    bulb_id = feed_bulb(hub)
    assert hub.get_public(plug_id)["kind"] == "switch"

    login(client)
    html = client.get(f"/dispositivos/{plug_id}").get_data(as_text=True)
    assert "Automático (tomada/interruptor)" in html
    assert 'name="kind_1"' not in client.get(f"/dispositivos/{bulb_id}").get_data(as_text=True)  # lâmpada de verdade

    # o administrador escolhe "Luz" pela página
    client.post(f"/dispositivos/{plug_id}", data={"csrf": csrf(client, f"/dispositivos/{plug_id}"),
                                                  "name": "", "room_id": "", "kind_1": "light"})
    d = hub.get_public(plug_id)
    assert d["kind"] == "light" and d["relays"][0]["type"] == "light"
    # a descoberta chega de novo: a escolha continua
    hub.handle("tasmota/discovery/A4CF12345678/config", json.dumps(DISCOVERY_PLUG))
    assert hub.get_public(plug_id)["relays"][0]["type"] == "light"

    # pela API: volta ao automático; valor inválido é recusado
    key = api_key(client)
    r = client.patch(f"/api/devices/{plug_id}", json={"relay_types": {"1": "auto"}}, headers=key)
    assert r.status_code == 200 and r.get_json()["kind"] == "switch"
    assert client.patch(f"/api/devices/{plug_id}", json={"relay_types": {"1": "fan"}}, headers=key).status_code == 400
    r = client.patch(f"/api/devices/{lamp['id']}", json={"relay_types": {"1": "relay"}}, headers=key)
    assert r.get_json()["relays"][0]["type"] == "relay" and r.get_json()["kind"] == "switch"


def test_login_required(client):
    assert client.get("/").status_code == 302
    assert client.get("/api/devices").status_code == 401
    assert login(client, pw="errada").status_code == 200
    assert login(client).status_code == 302
    for path in ["/", "/dispositivos", "/energia", "/diario", "/agendamentos", "/usuarios", "/configuracoes", "/conta"]:
        assert client.get(path).status_code == 200, path


def test_pages_with_devices(client, hub):
    plug = feed_plug(hub)
    feed_bulb(hub)
    login(client)
    html = client.get(f"/dispositivos/{plug}").get_data(as_text=True)
    assert "Tomada TV" in html and "Console" in html
    assert client.get("/dispositivos/999").status_code == 404


def test_api_control_and_roles(client, hub, sent):
    plug = feed_plug(hub)
    bulb = feed_bulb(hub)
    admin = api_key(client)
    # cria um usuário comum
    login(client)
    client.post("/usuarios", data={"csrf": csrf(client, "/usuarios"), "username": "bia", "password": "segredo456"})
    user = api_key(client, "bia", "segredo456")

    r = client.get("/api/devices", headers=user)
    assert {d["name"] for d in r.get_json()["devices"]} == {"Tomada TV", "Luz da sala"}
    assert client.post(f"/api/devices/{plug}/power", json={"state": "ON"}, headers=user).status_code == 200
    assert sent[-1] == ("cmnd/tomada_tv/POWER1", "ON")
    assert client.post(f"/api/devices/{bulb}/light", json={"dimmer": 140, "color": "ff8000", "ct": 100}, headers=user).status_code == 200
    assert sent[-3:] == [("cmnd/luz_sala/Dimmer", "100"), ("cmnd/luz_sala/Color", "#FF8000"), ("cmnd/luz_sala/CT", "153")]
    # console: usuário comum só controle; admin qualquer comando
    assert client.post(f"/api/devices/{plug}/command", json={"command": "Reset 1"}, headers=user).status_code == 403
    assert client.post(f"/api/devices/{plug}/command", json={"command": "TelePeriod 60"}, headers=admin).status_code == 200
    assert sent[-1] == ("cmnd/tomada_tv/TelePeriod", "60")
    # edição só para admin
    assert client.patch(f"/api/devices/{plug}", json={"name": "TV"}, headers=user).status_code == 403
    r = client.patch(f"/api/devices/{plug}", json={"name": "TV", "hidden": True}, headers=admin)
    assert r.get_json()["name"] == "TV" and r.get_json()["hidden"] is True
    # pela sessão, alterações exigem o cabeçalho X-CSRF-Token
    assert client.post(f"/api/devices/{plug}/power", json={"state": "OFF"}).status_code == 400
    token = csrf(client, "/conta")
    assert client.post(f"/api/devices/{plug}/power", json={"state": "OFF"}, headers={"X-CSRF-Token": token}).status_code == 200


def test_history_energy_logbook(client, hub):
    plug = feed_plug(hub)
    h = api_key(client)
    keys = client.get(f"/api/devices/{plug}/history", headers=h).get_json()["keys"]
    assert "ENERGY.Power" in {k["key"] for k in keys}
    r = client.get(f"/api/devices/{plug}/history?key=ENERGY.Power&hours=24", headers=h).get_json()
    assert r["unit"] == "W" and r["points"][-1][1] == 45
    e = client.get("/api/energy?days=7", headers=h).get_json()
    assert e["devices"][0]["name"] == "Tomada TV" and e["devices"][0]["days"][-1] == 0.8 and e["power"] == 45
    log = client.get("/api/logbook", headers=h).get_json()["entries"]
    assert any("Novo aparelho" in x["text"] for x in log)


def test_schedules(client, hub, sent, app):
    plug = feed_plug(hub)
    admin = api_key(client)
    r = client.post("/api/schedules", json={"device_id": plug, "action": "on", "relay": 1, "time": "07:30",
                                            "days": [0, 1, 2, 3, 4], "name": "Manhã"}, headers=admin)
    assert r.status_code == 201, r.get_json()
    s = r.get_json()
    assert s["command"] == "POWER1" and s["value"] == "ON" and s["days_text"] == "Dias úteis"
    tz = ZoneInfo("America/Sao_Paulo")
    monday = datetime(2026, 12, 14, 7, 30, tzinfo=tz)
    assert scheduler.run_due(hub, app.config["DATABASE"], monday) == [s["id"]]
    assert sent[-1] == ("cmnd/tomada_tv/POWER1", "ON")
    assert scheduler.run_due(hub, app.config["DATABASE"], monday) == []  # uma vez por minuto
    sunday = datetime(2026, 12, 20, 7, 30, tzinfo=tz)
    assert scheduler.run_due(hub, app.config["DATABASE"], sunday) == []
    assert client.post("/api/schedules", json={"device_id": plug, "action": "on", "time": "25:00", "days": [1]},
                       headers=admin).status_code == 400


def test_rooms_and_overview_grouping(client, hub):
    plug = feed_plug(hub)
    login(client)
    client.post("/comodos", data={"csrf": csrf(client, "/configuracoes"), "name": "Sala"})
    room = client.get("/api/rooms").get_json()["rooms"][0]
    client.post(f"/dispositivos/{plug}", data={"csrf": csrf(client, f"/dispositivos/{plug}"), "name": "TV", "room_id": room["id"]})
    dev = client.get(f"/api/devices/{plug}").get_json()
    assert dev["room"] == "Sala" and dev["name"] == "TV"
    client.post(f"/comodos/{room['id']}/apagar", data={"csrf": csrf(client, "/configuracoes")})
    assert client.get(f"/api/devices/{plug}").get_json()["room"] == ""


def test_ignore_and_restore(client, hub):
    plug = feed_plug(hub)
    login(client)
    client.post(f"/dispositivos/{plug}/ignorar", data={"csrf": csrf(client, "/dispositivos")})
    assert client.get("/api/devices").get_json()["devices"] == []
    hub.handle("stat/tomada_tv/POWER", "ON")  # mensagens de ignorados são descartadas
    client.post(f"/dispositivos/{plug}/restaurar", data={"csrf": csrf(client, "/dispositivos")})
    assert client.get(f"/api/devices/{plug}").get_json()["relays"][0]["state"] == "OFF"


def test_api_login_logout(client):
    assert client.post("/api/login", json={"username": "ana", "password": "x"}).status_code == 401
    h = api_key(client)
    assert client.get("/api/me", headers=h).get_json()["is_admin"] is True
    assert client.post("/api/logout", headers=h).status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401


def test_events_stream(client, hub):
    h = api_key(client)
    r = client.get("/api/events", headers=h)
    it = r.response
    first = next(it)
    first = first.decode() if isinstance(first, bytes) else first
    assert first.startswith("event: hello")
    feed_plug(hub)
    chunk = next(it)
    chunk = chunk.decode() if isinstance(chunk, bytes) else chunk
    assert chunk.startswith("event: ")
    r.close()


def test_broker_settings(client, hub, app, tmp_path, sent):
    login(client)
    token = csrf(client, "/configuracoes")
    assert hub.cfg["host"] == ""

    r = client.post("/configuracoes/broker", data={"csrf": token, "host": "192.168.1.3", "port": "1884",
                                                    "user": "myhome", "password": "pw1"}, follow_redirects=True)
    assert r.status_code == 200
    assert (hub.cfg["host"], hub.cfg["port"], hub.cfg["user"], hub.cfg["password"]) == ("192.168.1.3", 1884, "myhome", "pw1")
    html = r.get_data(as_text=True)
    assert 'value="192.168.1.3"' in html and "pw1" not in html  # a senha nunca volta para a página
    assert "MqttHost 192.168.1.3; MqttPort 1884" in html

    # senha em branco mantém a atual; a caixa "Remover a senha" apaga
    client.post("/configuracoes/broker", data={"csrf": token, "host": "broker.local", "port": "1883", "user": "myhome", "password": ""})
    assert (hub.cfg["host"], hub.cfg["password"]) == ("broker.local", "pw1")
    client.post("/configuracoes/broker", data={"csrf": token, "host": "broker.local", "port": "1883", "user": "myhome",
                                               "clear_password": "1"})
    assert hub.cfg["password"] == ""

    # valores inválidos não são salvos
    for bad in ({"host": "http://x", "port": "1883"}, {"host": "x", "port": "70000"}, {"host": "x", "port": "abc"}):
        r = client.post("/configuracoes/broker", data={"csrf": token, "user": "", **bad}, follow_redirects=True)
        assert "inválid" in r.get_data(as_text=True)
    assert hub.cfg["host"] == "broker.local"

    # fica salvo no banco: um servidor novo com o mesmo banco usa o mesmo broker
    again = create_app({"DATABASE": app.config["DATABASE"], "START_HUB": False, "MQTT_PUBLISH": lambda t, p: None})
    assert again.extensions["myhome_hub"].cfg["host"] == "broker.local"

    # usuário comum não altera o broker
    client.post("/usuarios", data={"csrf": csrf(client, "/usuarios"), "username": "bia", "password": "segredo456"})
    other = app.test_client()
    login(other, "bia", "segredo456")
    r = other.post("/configuracoes/broker", data={"csrf": csrf(other, "/"), "host": "evil", "port": "1883"})
    assert r.status_code == 403
    assert hub.cfg["host"] == "broker.local"


# ---------------------------------------------------------------------- LG ThinQ (API simulada)

AC_PROFILE = {"property": {
    "airConJobMode": {"currentJobMode": {"type": "enum", "mode": ["r", "w"],
                                         "value": {"r": ["COOL", "AIR_DRY", "FAN"], "w": ["COOL", "AIR_DRY", "FAN"]}}},
    "operation": {"airConOperationMode": {"type": "enum", "mode": ["r", "w"],
                                          "value": {"r": ["POWER_ON", "POWER_OFF"], "w": ["POWER_ON", "POWER_OFF"]}}},
    "temperature": {"currentTemperature": {"type": "number", "mode": ["r"]},
                    "targetTemperature": {"type": "range", "mode": ["r", "w"],
                                          "value": {"r": {"min": 16, "max": 30, "step": 1}, "w": {"min": 16, "max": 30, "step": 1}}},
                    "unit": {"type": "enum", "mode": ["r"], "value": {"r": ["C", "F"]}}},
    "airFlow": {"windStrength": {"type": "enum", "mode": ["r", "w"], "value": {"r": ["LOW", "MID", "HIGH"], "w": ["LOW", "MID", "HIGH"]}}},
    "timer": {"relativeHourToStop": {"type": "number", "mode": ["r"]}, "relativeMinuteToStop": {"type": "number", "mode": ["r"]}},
}}
WASHER_PROFILE = {"property": [{"location": {"locationName": "MAIN"},
    "runState": {"currentState": {"type": "enum", "mode": ["r"], "value": {"r": ["POWER_OFF", "RUNNING", "END"]}}},
    "remoteControlEnable": {"remoteControlEnabled": {"type": "boolean", "mode": ["r"], "value": {"r": [True, False]}}},
    "timer": {"remainHour": {"type": "number", "mode": ["r"]}, "remainMinute": {"type": "number", "mode": ["r"]}}}]}


class FakeLG:
    def __init__(self):
        self.calls = []
        self.ac = {"airConJobMode": {"currentJobMode": "COOL"}, "operation": {"airConOperationMode": "POWER_OFF"},
                   "temperature": {"currentTemperature": 27.5, "targetTemperature": 23, "unit": "C"},
                   "airFlow": {"windStrength": "MID"}, "timer": {"relativeHourToStop": 0, "relativeMinuteToStop": 0}}
        self.washer = [{"location": {"locationName": "MAIN"}, "runState": {"currentState": "RUNNING"},
                        "remoteControlEnable": {"remoteControlEnabled": False}, "timer": {"remainHour": 0, "remainMinute": 35}}]
        self.washer_online = True

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        assert url.startswith("https://api-aic.lgthinq.com/")
        assert headers["Authorization"] == "Bearer tok-1234567890" and headers["x-country"] == "BR"
        assert headers["x-api-key"] and headers["x-client-id"].startswith("myhome-")
        path = url.split(".com/", 1)[1]
        ok = lambda r: (200, json.dumps({"messageId": "x", "response": r}).encode())
        if path == "devices":
            return ok([{"deviceId": "ac1", "deviceInfo": {"deviceType": "DEVICE_AIR_CONDITIONER", "modelName": "S4-W12", "alias": "Ar do quarto"}},
                       {"deviceId": "wm1", "deviceInfo": {"deviceType": "DEVICE_WASHER", "modelName": "WD11", "alias": "Lavadora"}}])
        if path == "devices/ac1/profile":
            return ok(AC_PROFILE)
        if path == "devices/wm1/profile":
            return ok(WASHER_PROFILE)
        if path == "devices/ac1/state":
            return ok(self.ac)
        if path == "devices/wm1/state":
            if not self.washer_online:
                return 400, json.dumps({"error": {"code": "1222", "message": "Not connected device"}}).encode()
            return ok(self.washer)
        if path == "devices/ac1/control" and method == "POST":
            assert headers["x-conditional-control"] == "true"
            payload = json.loads(body)
            for res, props in payload.items():
                self.ac.setdefault(res, {}).update(props)
            return ok({})
        return 404, b'{"error": {"code": "1000", "message": "not found"}}'


@pytest.fixture
def lgfake():
    return FakeLG()


@pytest.fixture
def lgapp(tmp_path, sent, lgfake):
    return create_app({"DATABASE": str(tmp_path / "lg.db"), "INITIAL_USER": "ana", "INITIAL_PASSWORD": "segredo123",
                       "TIMEZONE": "America/Sao_Paulo", "START_HUB": False, "THINQ_HTTP": lgfake,
                       "MQTT_PUBLISH": lambda topic, payload: sent.append((topic, payload))})


def test_thinq_parse_profile():
    from myhome import thinq as lg
    specs = {s["id"]: s for s in lg.parse_profile(AC_PROFILE)}
    assert "temperature.unit" not in specs
    assert specs["timer.relativeToStop"]["type"] == "duration"
    assert specs["temperature.targetTemperature"]["min"] == 16 and specs["temperature.targetTemperature"]["unit"] == "°C"
    assert lg.power_spec(list(specs.values()))["id"] == "operation.airConOperationMode"
    w = {s["id"]: s for s in lg.parse_profile(WASHER_PROFILE)}
    assert w["runState@MAIN.currentState"]["name"] == "Estado"  # um local só: sem o nome do local
    values = lg.parse_state([{"location": {"locationName": "MAIN"}, "timer": {"remainHour": 1, "remainMinute": 5}}], list(w.values()))
    assert values["timer@MAIN.remain"] == 65
    assert lg.format_value(w["timer@MAIN.remain"], 65) == "1 h 05 min"
    assert lg.control_payload({"resource": "temperatureInUnits", "location": "FRIDGE", "key": "targetTemperatureC"}, 3) == \
        {"temperatureInUnits": {"locationName": "FRIDGE", "targetTemperatureC": 3}}
    assert lg.region("BR") == "aic" and lg.region("KR") == "kic" and lg.region("DE") == "eic"
    with pytest.raises(ValueError):
        lg.check_value(specs["temperature.targetTemperature"], 40)
    with pytest.raises(ValueError):
        lg.check_value(specs["airConJobMode.currentJobMode"], "HEAT")
    with pytest.raises(ValueError):
        lg.check_value(specs["temperature.currentTemperature"], 20)


def test_thinq_settings_and_devices(lgapp, lgfake, sent):
    hub = lgapp.extensions["myhome_hub"]
    hub.CLOUD_AFTER_CONTROL = 3600  # sem releitura automática no teste
    client = lgapp.test_client()
    login(client)
    r = client.post("/configuracoes/lg", data={"csrf": csrf(client, "/configuracoes"), "token": "tok-1234567890",
                                               "country": "br"}, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "LG ThinQ conectado: 2 aparelhos encontrados." in html
    assert "tok-1234567890" not in html  # o token nunca volta para a página

    key = api_key(client)
    devs = {d["name"]: d for d in client.get("/api/devices", headers=key).get_json()["devices"]}
    ac, wm = devs["Ar do quarto"], devs["Lavadora"]
    assert ac["kind"] == "appliance" and ac["icon"] == "air-conditioner" and ac["online"]
    assert ac["relays"] == [{"index": 1, "type": "relay", "name": "Ar do quarto", "state": "OFF"}]
    assert ac["status"] == "Desligado"
    assert [s["name"] for s in ac["sensors"]] == ["Temperatura", "Termina em"]
    props = {p["id"]: p for p in ac["properties"]}
    assert props["airConJobMode.currentJobMode"]["text"] == "Refrigerar"
    assert {"value": "AIR_DRY", "label": "Desumidificar"} in props["airConJobMode.currentJobMode"]["options"]
    assert props["temperature.targetTemperature"]["max"] == 30
    assert wm["relays"] == [] and wm["status"] == "Em funcionamento · 35 min"

    # ligar pelo mesmo caminho dos cartões (POWER), com quem mandou no diário
    assert client.post(f"/api/devices/{ac['id']}/power", json={"state": "ON"}, headers=key).status_code == 200
    assert lgfake.calls[-1][3] == {"operation": {"airConOperationMode": "POWER_ON"}}
    hub.thinq_poll(ac["id"])
    assert client.get(f"/api/devices/{ac['id']}", headers=key).get_json()["relays"][0]["state"] == "ON"
    texts = [e["text"] for e in client.get("/api/logbook", headers=key).get_json()["entries"]]
    assert "Ar do quarto ligou (por ana)" in texts

    # propriedades: validação pelo perfil
    r = client.post(f"/api/devices/{ac['id']}/property", json={"id": "temperature.targetTemperature", "value": 21}, headers=key)
    assert r.status_code == 200 and lgfake.calls[-1][3] == {"temperature": {"targetTemperature": 21}}
    assert client.post(f"/api/devices/{ac['id']}/property", json={"id": "temperature.targetTemperature", "value": 45},
                       headers=key).status_code == 400
    assert client.post(f"/api/devices/{ac['id']}/property", json={"id": "nada", "value": 1}, headers=key).status_code == 400
    n = len(lgfake.calls)
    assert client.post(f"/api/devices/{wm['id']}/power", json={"state": "ON"}, headers=key).status_code == 502
    assert len(lgfake.calls) == n  # a lavadora não liga pela API: nada é enviado

    # mudança de estado vai para o diário e o aparelho desconectado fica offline
    lgfake.washer[0]["runState"]["currentState"] = "END"
    hub.thinq_sync()
    texts = [e["text"] for e in client.get("/api/logbook", headers=key).get_json()["entries"]]
    assert "Lavadora: Estado → Fim" in texts
    lgfake.washer_online = False
    hub.thinq_sync()
    assert not client.get(f"/api/devices/{wm['id']}", headers=key).get_json()["online"]

    # histórico das medidas com o nome certo
    keys = client.get(f"/api/devices/{ac['id']}/history", headers=key).get_json()["keys"]
    assert {"key": "temperature.currentTemperature", "name": "Temperatura", "unit": "°C", "step": False} in keys

    # páginas abrem
    assert client.get(f"/dispositivos/{ac['id']}").status_code == 200
    assert client.get("/").status_code == 200

    # desligar a integração
    client.post("/configuracoes/lg", data={"csrf": csrf(client, "/configuracoes"), "country": "BR", "remove": "1"})
    assert hub.thinq_cfg["token"] == ""


def test_thinq_bad_token(lgapp):
    def denied(method, url, headers, body):
        return 401, json.dumps({"error": {"code": "1103", "message": "Invalid token"}}).encode()
    hub = lgapp.extensions["myhome_hub"]
    hub._thinq_http = denied
    client = lgapp.test_client()
    login(client)
    r = client.post("/configuracoes/lg", data={"csrf": csrf(client, "/configuracoes"), "token": "tok-errado-123",
                                               "country": "BR"}, follow_redirects=True)
    assert "token inválido ou expirado" in r.get_data(as_text=True)


# ---------------------------------------------------------------------- SmartThings

ST_DEVICES = [
    {"deviceId": "lamp-1", "label": "Luz do quarto", "name": "c2c-rgbw", "ocf": {},
     "components": [{"id": "main", "capabilities": [{"id": "switch"}, {"id": "switchLevel"}, {"id": "colorTemperature"},
                                                    {"id": "healthCheck"}],
                     "categories": [{"name": "Light", "categoryType": "manufacturer"}]}]},
    {"deviceId": "wm-1", "label": "Lavadora", "ocf": {"modelNumber": "WW11T"},
     "components": [{"id": "main", "capabilities": [{"id": "switch"}, {"id": "washerOperatingState"},
                                                    {"id": "powerConsumptionReport"}],
                     "categories": [{"name": "Washer"}]}]},
    {"deviceId": "door-1", "label": "Porta da sala",
     "components": [{"id": "main", "capabilities": [{"id": "contactSensor"}, {"id": "temperatureMeasurement"},
                                                    {"id": "battery"}],
                     "categories": [{"name": "ContactSensor"}]}]},
    {"deviceId": "fridge-1", "label": "Geladeira",
     "components": [{"id": "main", "capabilities": [{"id": "contactSensor"}], "categories": [{"name": "Refrigerator"}]},
                    {"id": "cooler", "capabilities": [{"id": "temperatureMeasurement"}, {"id": "thermostatCoolingSetpoint"}]},
                    {"id": "freezer", "capabilities": [{"id": "temperatureMeasurement"}]}]},
    {"deviceId": "ac-1", "label": "Ar da sala",
     "components": [{"id": "main", "capabilities": [{"id": "switch"}, {"id": "airConditionerMode"},
                                                    {"id": "thermostatCoolingSetpoint"}, {"id": "temperatureMeasurement"}],
                     "categories": [{"name": "AirConditioner"}]}]},
]


def _in_minutes(n):
    from datetime import timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(minutes=n, seconds=20)).isoformat().replace("+00:00", "Z")


def _v(value, unit=None):
    return {"value": value, **({"unit": unit} if unit else {})}


class FakeST:
    def __init__(self):
        self.calls = []
        self.commands = []
        self.code_ok = "codigo-bom"
        self.refresh_n = 0
        self.access = "acc-0"
        self.refresh_token = "ref-0"
        self.offline = set()
        self.status = {
            "lamp-1": {"main": {"switch": {"switch": _v("off")}, "switchLevel": {"level": _v(60, "%")},
                                "colorTemperature": {"colorTemperature": _v(2700, "K")}}},
            "wm-1": {"main": {"switch": {"switch": _v("on")},
                              "washerOperatingState": {"machineState": _v("run"), "washerJobState": _v("wash"),
                                                       "completionTime": _v(_in_minutes(35))},
                              "powerConsumptionReport": {"powerConsumption": _v({"energy": 152300, "power": 300})}}},
            "door-1": {"main": {"contactSensor": {"contact": _v("closed")},
                                "temperatureMeasurement": {"temperature": _v(24.5, "C")}, "battery": {"battery": _v(87, "%")}}},
            "fridge-1": {"main": {"contactSensor": {"contact": _v("closed")}},
                         "cooler": {"temperatureMeasurement": {"temperature": _v(4, "C")},
                                    "thermostatCoolingSetpoint": {"coolingSetpoint": _v(3, "C")}},
                         "freezer": {"temperatureMeasurement": {"temperature": _v(-18, "C")}}},
            "ac-1": {"main": {"switch": {"switch": _v("on")},
                              "airConditionerMode": {"airConditionerMode": _v("cool"),
                                                     "supportedAcModes": _v(["cool", "dry", "wind", "auto"])},
                              "thermostatCoolingSetpoint": {"coolingSetpoint": _v(23, "C"),
                                                            "coolingSetpointRange": _v({"minimum": 16, "maximum": 30, "step": 1}, "C")},
                              "temperatureMeasurement": {"temperature": _v(26, "C")}}},
        }

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if url == "https://auth-global.api.smartthings.com/oauth/token":
            assert headers["Authorization"] == "Basic " + __import__("base64").b64encode(b"cid-12345678:segredo-app").decode()
            form = dict(__import__("urllib.parse").parse.parse_qsl(body.decode()))
            if form["grant_type"] == "authorization_code":
                if form["code"] != self.code_ok:
                    return 400, b'{"error": "invalid_grant"}'
                assert form["redirect_uri"].endswith("/configuracoes/smartthings/retorno")
            elif form["grant_type"] == "refresh_token":
                if form["refresh_token"] != self.refresh_token:
                    return 401, b'{"error": "invalid_grant"}'
                self.refresh_n += 1
            self.access, self.refresh_token = f"acc-{len(self.calls)}", f"ref-{len(self.calls)}"
            return 200, json.dumps({"access_token": self.access, "refresh_token": self.refresh_token,
                                    "expires_in": 86399}).encode()
        assert url.startswith("https://api.smartthings.com/v1/")
        if headers["Authorization"] != f"Bearer {self.access}":
            return 401, b'{"error": {"code": "UnauthorizedError", "message": "Unauthorized"}}'
        path = url.split("/v1/", 1)[1]
        if path == "devices":
            return 200, json.dumps({"items": ST_DEVICES[:3], "_links": {"next": {"href": "https://api.smartthings.com/v1/devices?page=1"}}}).encode()
        if path == "devices?page=1":
            return 200, json.dumps({"items": ST_DEVICES[3:], "_links": {}}).encode()
        parts = path.split("/")
        dev_id = parts[1]
        if parts[-1] == "status":
            return 200, json.dumps({"components": self.status[dev_id]}).encode()
        if parts[-1] == "health":
            return 200, json.dumps({"deviceId": dev_id, "state": "OFFLINE" if dev_id in self.offline else "ONLINE"}).encode()
        if parts[-1] == "commands" and method == "POST":
            cmds = json.loads(body)["commands"]
            self.commands.append((dev_id, cmds))
            for c in cmds:
                comp = self.status[dev_id][c["component"]]
                if c["command"] in ("on", "off"):
                    comp["switch"]["switch"] = _v(c["command"])
                elif c["command"] == "setLevel":
                    comp["switchLevel"]["level"] = _v(c["arguments"][0], "%")
            return 200, b'{"results": [{"status": "ACCEPTED"}]}'
        return 404, b'{"error": {"message": "not found"}}'


@pytest.fixture
def stfake():
    return FakeST()


@pytest.fixture
def stapp(tmp_path, sent, stfake):
    return create_app({"DATABASE": str(tmp_path / "st.db"), "INITIAL_USER": "ana", "INITIAL_PASSWORD": "segredo123",
                       "TIMEZONE": "America/Sao_Paulo", "START_HUB": False, "ST_HTTP": stfake,
                       "MQTT_PUBLISH": lambda topic, payload: sent.append((topic, payload))})


def test_smartthings_parse():
    from myhome import smartthings as stc
    status = {"components": FakeST().status["fridge-1"]}
    specs = {s["id"]: s for s in stc.parse_device(ST_DEVICES[3], status)}
    assert specs["cooler.temperatureMeasurement.temperature"]["name"] == "Temperatura (Refrigerador)"
    assert specs["cooler.thermostatCoolingSetpoint.coolingSetpoint"]["type"] == "number"  # sem faixa: número livre
    stc.check_value(specs["cooler.thermostatCoolingSetpoint.coolingSetpoint"], 3)
    assert specs["main.contactSensor.contact"]["log"]
    values = stc.parse_status(status, list(specs.values()))
    assert values["freezer.temperatureMeasurement.temperature"] == -18
    assert stc.format_value(specs["main.contactSensor.contact"], "open") == "Aberto"
    ac = stc.parse_device(ST_DEVICES[4], {"components": FakeST().status["ac-1"]})
    mode = next(s for s in ac if s["attribute"] == "airConditionerMode")
    assert mode["options"] == ["cool", "dry", "wind", "auto"] and stc.format_value(mode, "dry") == "Desumidificar"
    assert stc.commands(mode, "dry") == [{"component": "main", "capability": "airConditionerMode",
                                          "command": "setAirConditionerMode", "arguments": ["dry"]}]
    sw = stc.power_spec(ac)
    assert stc.commands(sw, "on")[0]["command"] == "on" and stc.commands(sw, "on")[0]["arguments"] == []
    wm = stc.parse_device(ST_DEVICES[1], {})
    st = {"components": {"main": {"washerOperatingState": {"machineState": _v("run"),
                                                           "completionTime": _v("2026-12-18T10:35:00Z")}}}}
    vals = stc.parse_status(st, wm, now=datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("UTC")))
    assert vals["main.washerOperatingState.remaining"] == 35
    assert stc.code_from_input("https://httpbin.org/get?code=abc&state=xyz") == ("abc", "xyz")
    assert stc.code_from_input(" abc ") == ("abc", None)
    with pytest.raises(ValueError):
        stc.check_value(mode, "heat")


def test_smartthings_oauth_and_devices(stapp, stfake):
    hub = stapp.extensions["myhome_hub"]
    hub.CLOUD_AFTER_CONTROL = 3600
    client = stapp.test_client()
    login(client)
    token = csrf(client, "/configuracoes")
    r = client.post("/configuracoes/smartthings", data={"csrf": token, "client_id": "cid-12345678",
                                                        "client_secret": "segredo-app", "redirect_uri": ""})
    assert r.status_code == 302
    loc = r.headers["Location"]
    assert loc.startswith("https://api.smartthings.com/oauth/authorize?") and "client_id=cid-12345678" in loc
    state = re.search(r"state=([^&]+)", loc).group(1)

    # estado errado não entra
    r = client.get(f"/configuracoes/smartthings/retorno?code=codigo-bom&state=outro", follow_redirects=True)
    assert "não confere" in r.get_data(as_text=True) and not hub.st_ready()

    # de novo, agora com o retorno certo
    loc = client.post("/configuracoes/smartthings", data={"csrf": token, "client_id": "cid-12345678",
                                                          "client_secret": "", "redirect_uri": ""}).headers["Location"]
    state = re.search(r"state=([^&]+)", loc).group(1)
    r = client.get(f"/configuracoes/smartthings/retorno?code=codigo-bom&state={state}", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "SmartThings conectado: 5 aparelhos encontrados." in html
    assert "segredo-app" not in html and stfake.access not in html

    key = api_key(client)
    devs = {d["name"]: d for d in client.get("/api/devices", headers=key).get_json()["devices"]}
    lamp, wm, door, fridge, ac = (devs[n] for n in ("Luz do quarto", "Lavadora", "Porta da sala", "Geladeira", "Ar da sala"))
    assert lamp["source"] == "smartthings" and lamp["icon"] == "lightbulb"
    assert lamp["relays"] == [{"index": 1, "type": "light", "name": "Luz do quarto", "state": "OFF"}]
    assert lamp["status"] == "Apagada"
    assert wm["status"] == "Ligado · Lavando · 35 min"
    assert {s["name"]: s["value"] for s in wm["sensors"]}["Energia total"] == 152.3
    assert door["status"] == "Fechado · 24,5°C" and door["relays"] == []
    assert {s["name"] for s in fridge["sensors"]} == {"Temperatura (Refrigerador)", "Temperatura (Freezer)"}
    props = {p["id"]: p for p in ac["properties"]}
    assert {"value": "dry", "label": "Desumidificar"} in props["main.airConditionerMode.airConditionerMode"]["options"]
    sp = props["main.thermostatCoolingSetpoint.coolingSetpoint"]
    assert (sp["type"], sp["min"], sp["max"], sp["step"]) == ("range", 16, 30, 1)
    assert client.post(f"/api/devices/{ac['id']}/property", json={"id": sp["id"], "value": 35}, headers=key).status_code == 400
    assert client.post(f"/api/devices/{ac['id']}/property", json={"id": sp["id"], "value": 21}, headers=key).status_code == 200
    assert stfake.commands[-1] == ("ac-1", [{"component": "main", "capability": "thermostatCoolingSetpoint",
                                             "command": "setCoolingSetpoint", "arguments": [21]}])

    # ligar pelo caminho dos cartões e mudar o brilho
    assert client.post(f"/api/devices/{lamp['id']}/power", json={"state": "ON"}, headers=key).status_code == 200
    assert stfake.commands[-1] == ("lamp-1", [{"component": "main", "capability": "switch", "command": "on", "arguments": []}])
    r = client.post(f"/api/devices/{lamp['id']}/property", json={"id": "main.switchLevel.level", "value": 35}, headers=key)
    assert r.status_code == 200 and stfake.commands[-1][1][0]["arguments"] == [35]
    assert client.post(f"/api/devices/{lamp['id']}/property", json={"id": "main.switchLevel.level", "value": 150},
                       headers=key).status_code == 400
    hub.st_poll(lamp["id"])
    d = client.get(f"/api/devices/{lamp['id']}", headers=key).get_json()
    assert d["status"] == "Acesa · 35%"
    texts = [e["text"] for e in client.get("/api/logbook", headers=key).get_json()["entries"]]
    assert "Luz do quarto ligou (por ana)" in texts

    # porta abriu: diário; sensor fora do ar: offline
    stfake.status["door-1"]["main"]["contactSensor"]["contact"] = _v("open")
    stfake.offline.add("wm-1")
    assert hub.st_sync()
    texts = [e["text"] for e in client.get("/api/logbook", headers=key).get_json()["entries"]]
    assert "Porta da sala: Porta → Aberto" in texts
    assert not client.get(f"/api/devices/{wm['id']}", headers=key).get_json()["online"]

    # o acesso vence em 24 h: o MyHome renova sozinho e grava o refresh token novo
    hub.st_cfg["expires_at"] = 0
    assert hub.st_sync() and stfake.refresh_n == 1
    from myhome.app import load_smartthings
    from myhome import db as dbm
    with dbm.connect(stapp.config["DATABASE"]) as conn:
        assert load_smartthings(conn)["refresh_token"] == stfake.refresh_token

    # páginas abrem
    assert client.get(f"/dispositivos/{ac['id']}").status_code == 200
    assert client.get("/").status_code == 200
    assert "Conectado" in client.get("/configuracoes").get_data(as_text=True)

    # desligar
    client.post("/configuracoes/smartthings", data={"csrf": csrf(client, "/configuracoes"), "remove": "1"})
    assert not hub.st_ready() and hub.st_cfg["client_secret"] == ""


def test_smartthings_pasted_code(stapp, stfake):
    hub = stapp.extensions["myhome_hub"]
    client = stapp.test_client()
    login(client)
    token = csrf(client, "/configuracoes")
    loc = client.post("/configuracoes/smartthings", data={
        "csrf": token, "client_id": "cid-12345678", "client_secret": "segredo-app",
        "redirect_uri": "https://httpbin.org/get"}).headers["Location"]
    assert "redirect_uri=https%3A%2F%2Fhttpbin.org%2Fget" in loc
    state = re.search(r"state=([^&]+)", loc).group(1)
    hub.st_cfg["redirect_uri"] = "x/configuracoes/smartthings/retorno"  # o fake confere o final do endereço
    r = client.post("/configuracoes/smartthings/codigo", data={"csrf": token, "code": "codigo-ruim"}, follow_redirects=True)
    assert "A Samsung recusou o login" in r.get_data(as_text=True)
    r = client.post("/configuracoes/smartthings/codigo", data={
        "csrf": token, "code": f"https://httpbin.org/get?code=codigo-bom&state={state}"}, follow_redirects=True)
    assert "SmartThings conectado" in r.get_data(as_text=True)
