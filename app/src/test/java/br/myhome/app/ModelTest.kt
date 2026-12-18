package br.myhome.app

import br.myhome.app.api.Json
import br.myhome.app.api.MyHomeClient
import br.myhome.app.api.SseParser
import br.myhome.app.ui.entities
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelTest {

    private val lamp = """
        {"id": 3, "topic": "sala", "name": "Luz da sala", "kind": "light", "room_id": 1, "room": "Sala",
         "hidden": false, "online": true, "last_seen": "2026-12-17T12:00:00+00:00", "source": "mqtt",
         "ip": "192.168.1.50", "mac": "AA:BB", "model": "Sonoff", "firmware": "14.3.0", "hostname": "sala-1",
         "web_url": "http://192.168.1.50", "relays": [{"index": 1, "name": "Luz da sala", "type": "light", "state": "ON"}],
         "light": {"caps": ["dimmer", "ct"], "relay": 1, "dimmer": 60, "color": null, "ct": 300, "white": null},
         "shutters": {}, "sensors": [], "energy": null, "wifi": {"rssi": 80, "signal": -60, "ssid": "casa"}, "uptime": "1T02:03:04"}
    """.trimIndent()

    private val plug = """
        {"id": 5, "topic": "tomada", "name": "Tomada", "kind": "switch", "room_id": null, "room": "",
         "hidden": false, "online": true, "last_seen": null, "source": "mqtt", "ip": "", "mac": "", "model": "",
         "firmware": "", "hostname": "", "web_url": "",
         "relays": [{"index": 1, "name": "Tomada", "type": "switch", "state": "OFF"}], "light": null, "shutters": {"1": 40},
         "sensors": [{"key": "ENERGY.Power", "name": "Potência", "unit": "W", "value": 12.5, "icon": "flash", "source": "ENERGY"},
                     {"key": "AM2301.Temperature", "name": "Temperatura", "unit": "°C", "value": 22.7, "icon": "thermometer", "source": "AM2301"}],
         "energy": {"power": 12.5, "today": 0.31, "yesterday": null, "total": 10, "voltage": 220, "current": 0.06, "factor": 0.9},
         "wifi": null, "uptime": ""}
    """.trimIndent()

    private val ac = """
        {"id": 9, "topic": "thinq-abc", "name": "Ar do quarto", "kind": "appliance", "room_id": null, "room": "",
         "hidden": false, "online": true, "last_seen": null, "source": "thinq", "ip": "", "mac": "", "model": "S4-W12",
         "firmware": "", "hostname": "", "web_url": "", "relays": [{"index": 1, "type": "relay", "name": "Ar do quarto", "state": "ON"}],
         "light": null, "shutters": {}, "sensors": [{"key": "temperature.currentTemperatureC", "name": "Temperatura atual",
         "unit": "°C", "value": 27.5, "icon": "thermometer", "source": ""}], "energy": null, "wifi": null, "uptime": "",
         "icon": "air-conditioner", "type_name": "Ar-condicionado", "status": "Ligado · Refrigerar · 27,5°C",
         "properties": [
           {"id": "airConJobMode.currentJobMode", "name": "Modo", "type": "enum", "writable": true, "unit": "", "value": "COOL",
            "text": "Refrigerar", "options": [{"value": "COOL", "label": "Refrigerar"}, {"value": "FAN", "label": "Ventilar"}]},
           {"id": "temperature.targetTemperatureC", "name": "Temperatura desejada", "type": "range", "writable": true,
            "unit": "°C", "value": 23, "text": "23°C", "min": 18, "max": 30, "step": 0.5},
           {"id": "error", "name": "Erro", "type": "enum", "writable": false, "unit": "", "value": null, "text": ""}]}
    """.trimIndent()

    @Test fun parsesThinqAppliance() {
        val d = Json.device(JSONObject(ac))
        assertEquals("air-conditioner", d.icon)
        assertEquals("Ar-condicionado", d.typeName)
        assertEquals(3, d.properties.size)
        val mode = d.properties[0]
        assertEquals("COOL", mode.value)
        assertEquals("Ventilar", mode.options!![1].label)
        val t = d.properties[1]
        assertEquals(18.0, t.min!!, 0.0)
        assertEquals(0.5, t.step!!, 0.0)
        assertNull(d.properties[2].value)
        assertNull(d.properties[2].options)
        val e = entities(d).single()
        assertEquals("appliance", e.kind)
        assertEquals("Ligado · Refrigerar · 27,5°C", e.state)
        assertTrue(e.on)
        assertEquals(1, e.relay)
        assertEquals(23.5, br.myhome.app.ui.propSnap(23.4, 18.0, 0.5), 1e-9)
        assertEquals(24L, br.myhome.app.ui.propValue(24.0))
        assertEquals(23.5, br.myhome.app.ui.propValue(23.5))
    }

    @Test fun smartThingsLightIsALightTile() {
        val json = JSONObject(ac).put("source", "smartthings").put("icon", "lightbulb").put("status", "Acesa · 60%")
        json.put("relays", org.json.JSONArray().put(JSONObject().put("index", 1).put("type", "light").put("name", "Luz").put("state", "ON")))
        val e = entities(Json.device(json)).single()
        assertEquals("light", e.kind)
        assertEquals("Acesa · 60%", e.state)
        assertTrue(e.on)
    }

    @Test fun parsesDevice() {
        val d = Json.device(JSONObject(lamp))
        assertEquals(3, d.id)
        assertEquals(1, d.roomId)
        assertTrue(d.relays.single().on)
        assertEquals(60, d.light?.dimmer)
        assertNull(d.light?.color)
        assertEquals(-60, d.wifi?.signal)
        assertTrue(d.relayIsLight(d.relays[0]))
    }

    @Test fun parsesNullsAndShutters() {
        val d = Json.device(JSONObject(plug))
        assertNull(d.roomId)
        assertNull(d.lastSeen)
        assertEquals(mapOf(1 to 40), d.shutters)
        assertEquals(12.5, d.energy?.power!!, 0.0)
        assertNull(d.energy?.yesterday)
        assertFalse(d.relayIsLight(d.relays[0]))
    }

    @Test fun lightEntityShowsDimmer() {
        val e = entities(Json.device(JSONObject(lamp)))
        assertEquals(1, e.size)
        assertEquals("light", e[0].kind)
        assertEquals("Acesa · 60%", e[0].state)
    }

    @Test fun plugEntities() {
        val e = entities(Json.device(JSONObject(plug)))
        assertEquals(listOf("switch", "shutter", "sensor", "energy"), e.map { it.kind })
        assertEquals("Desligado", e[0].state)
        assertEquals("40% aberta", e[1].state)
        assertEquals("Temperatura", e[2].name)
        assertEquals("22,7°C · Tomada", e[2].state)
        assertEquals("12,5 W · Tomada", e[3].state)
    }

    @Test fun history() {
        val h = Json.history(JSONObject("""{"key":"POWER1","name":"Relé","unit":"","step":true,"points":[["2026-12-17T10:00:00+00:00",1],["2026-12-17T11:00:00+00:00",0]]}"""))
        assertTrue(h.step)
        assertEquals(2, h.points.size)
        assertEquals(0.0, h.points[1].second, 0.0)
    }

    @Test fun sseParser() {
        val got = mutableListOf<Pair<String, String>>()
        val p = SseParser { t, d -> got += t to d }
        listOf(": ping", "", "event: device", "data: {\"a\":1}", "", "data: x", "data: y", "").forEach(p::feed)
        assertEquals(listOf("device" to "{\"a\":1}", "message" to "x\ny"), got)
    }

    @Test fun normalize() {
        assertEquals("http://192.168.1.3:8099", MyHomeClient.normalize(" 192.168.1.3:8099/ "))
        assertEquals("https://casa.example", MyHomeClient.normalize("https://casa.example/"))
    }
}
