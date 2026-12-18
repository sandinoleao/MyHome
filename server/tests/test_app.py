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
