package br.myhome.app.api

import org.json.JSONArray
import org.json.JSONObject

/** Dados da API do servidor MyHome (docs/API.md). */

data class User(val id: Int, val username: String, val name: String, val isAdmin: Boolean) {
    val displayName: String get() = name.ifBlank { username }
}

data class Room(val id: Int, val name: String, val position: Int)

data class Relay(val index: Int, val name: String, val type: String, val state: String?) {
    val on: Boolean get() = state == "ON"
}

data class Light(
    val caps: List<String>, val relay: Int, val dimmer: Int?, val color: String?, val ct: Int?, val white: Int?,
)

data class Sensor(
    val key: String, val name: String, val unit: String, val value: Double, val icon: String, val source: String,
)

data class Energy(
    val power: Double?, val today: Double?, val yesterday: Double?, val total: Double?,
    val voltage: Double?, val current: Double?, val factor: Double?,
)

data class Wifi(val rssi: Int?, val signal: Int?, val ssid: String)

data class PropOption(val value: Any, val label: String)

/** Propriedade de um aparelho LG ThinQ: enum, boolean, range (número com faixa), number, duration ou string. */
data class Property(
    val id: String, val name: String, val type: String, val writable: Boolean, val unit: String,
    val value: Any?, val text: String, val options: List<PropOption>?,
    val min: Double?, val max: Double?, val step: Double?,
)

data class Device(
    val id: Int,
    val topic: String,
    val name: String,
    /** light, switch, shutter, sensor ou appliance (LG ThinQ) */
    val kind: String,
    val roomId: Int?,
    val room: String,
    val hidden: Boolean,
    val online: Boolean,
    val lastSeen: String?,
    val source: String,
    val ip: String,
    val mac: String,
    val model: String,
    val firmware: String,
    val hostname: String,
    val webUrl: String,
    val relays: List<Relay>,
    val light: Light?,
    /** Posição (%) de cada persiana, pelo número dela. */
    val shutters: Map<Int, Int?>,
    val sensors: List<Sensor>,
    val energy: Energy?,
    val wifi: Wifi?,
    val uptime: String,
    /** Só nos aparelhos LG: ícone do tipo, nome do tipo, resumo do estado e propriedades. */
    val icon: String = "",
    val typeName: String = "",
    val status: String = "",
    val properties: List<Property> = emptyList(),
) {
    fun relayIsLight(r: Relay): Boolean = r.type == "light" || (light != null && light.relay == r.index)
}

data class HistoryKey(val key: String, val name: String, val unit: String, val step: Boolean)

data class History(val key: String, val name: String, val unit: String, val step: Boolean, val points: List<Pair<String, Double>>)

data class EnergyDevice(
    val id: Int, val name: String, val room: String, val online: Boolean, val energy: Energy?,
    val days: List<Double>, val total: Double,
)

data class EnergyReport(val days: List<String>, val devices: List<EnergyDevice>, val total: Double, val power: Double)

data class LogEntry(val id: Long, val at: String, val deviceId: Int?, val text: String)

data class Schedule(
    val id: Int, val name: String, val deviceId: Int, val deviceName: String, val command: String, val value: String,
    val action: String, val time: String, val days: String, val daysText: String, val enabled: Boolean, val lastRun: String?,
)

// ---------------------------------------------------------------------- leitura do JSON

private fun JSONObject.str(key: String): String = if (isNull(key)) "" else optString(key, "")
private fun JSONObject.strOrNull(key: String): String? = if (!has(key) || isNull(key)) null else optString(key)
private fun JSONObject.intOrNull(key: String): Int? = if (!has(key) || isNull(key)) null else optDouble(key).takeIf { !it.isNaN() }?.toInt()
private fun JSONObject.dblOrNull(key: String): Double? = if (!has(key) || isNull(key)) null else optDouble(key).takeIf { !it.isNaN() }
private inline fun <T> JSONArray?.map(f: (JSONObject) -> T): List<T> =
    if (this == null) emptyList() else (0 until length()).map { f(getJSONObject(it)) }

object Json {
    fun user(o: JSONObject) = User(o.getInt("id"), o.str("username"), o.str("name"), o.optBoolean("is_admin"))

    fun room(o: JSONObject) = Room(o.getInt("id"), o.str("name"), o.optInt("position"))

    fun device(o: JSONObject): Device {
        val light = o.optJSONObject("light")?.let { l ->
            val caps = l.optJSONArray("caps")
            Light(
                caps = if (caps == null) emptyList() else (0 until caps.length()).map { caps.getString(it) },
                relay = l.optInt("relay", 1), dimmer = l.intOrNull("dimmer"), color = l.strOrNull("color"),
                ct = l.intOrNull("ct"), white = l.intOrNull("white"),
            )
        }
        val shutters = mutableMapOf<Int, Int?>()
        o.optJSONObject("shutters")?.let { s ->
            for (k in s.keys()) k.toIntOrNull()?.let { shutters[it] = s.intOrNull(k) }
        }
        val energy = o.optJSONObject("energy")?.let { e ->
            Energy(e.dblOrNull("power"), e.dblOrNull("today"), e.dblOrNull("yesterday"), e.dblOrNull("total"),
                e.dblOrNull("voltage"), e.dblOrNull("current"), e.dblOrNull("factor"))
        }
        val wifi = o.optJSONObject("wifi")?.let { w -> Wifi(w.intOrNull("rssi"), w.intOrNull("signal"), w.str("ssid")) }
        return Device(
            id = o.getInt("id"), topic = o.str("topic"), name = o.str("name"), kind = o.str("kind"),
            roomId = o.intOrNull("room_id"), room = o.str("room"), hidden = o.optBoolean("hidden"),
            online = o.optBoolean("online"), lastSeen = o.strOrNull("last_seen"), source = o.str("source"),
            ip = o.str("ip"), mac = o.str("mac"), model = o.str("model"), firmware = o.str("firmware"),
            hostname = o.str("hostname"), webUrl = o.str("web_url"),
            relays = o.optJSONArray("relays").map { Relay(it.getInt("index"), it.str("name"), it.str("type"), it.strOrNull("state")) },
            light = light, shutters = shutters.toSortedMap(),
            sensors = o.optJSONArray("sensors").map {
                Sensor(it.str("key"), it.str("name"), it.str("unit"), it.optDouble("value"), it.str("icon"), it.str("source"))
            },
            energy = energy, wifi = wifi, uptime = o.str("uptime"),
            icon = o.str("icon"), typeName = o.str("type_name"), status = o.str("status"),
            properties = o.optJSONArray("properties").map { property(it) },
        )
    }

    private fun jsonValue(v: Any?): Any? = if (v == null || v == JSONObject.NULL) null else v

    fun property(o: JSONObject) = Property(
        id = o.str("id"), name = o.str("name"), type = o.str("type"), writable = o.optBoolean("writable"),
        unit = o.str("unit"), value = jsonValue(o.opt("value")), text = o.str("text"),
        options = o.optJSONArray("options")?.let { arr ->
            (0 until arr.length()).map { i -> arr.getJSONObject(i).let { PropOption(it.get("value"), it.str("label")) } }
        },
        min = o.dblOrNull("min"), max = o.dblOrNull("max"), step = o.dblOrNull("step"),
    )

    fun historyKey(o: JSONObject) = HistoryKey(o.str("key"), o.str("name"), o.str("unit"), o.optBoolean("step"))

    fun history(o: JSONObject): History {
        val arr = o.optJSONArray("points") ?: JSONArray()
        val points = (0 until arr.length()).map { i -> arr.getJSONArray(i).let { it.getString(0) to it.getDouble(1) } }
        return History(o.str("key"), o.str("name"), o.str("unit"), o.optBoolean("step"), points)
    }

    fun energy(o: JSONObject): EnergyReport {
        val days = o.optJSONArray("days") ?: JSONArray()
        return EnergyReport(
            days = (0 until days.length()).map { days.getString(it) },
            devices = o.optJSONArray("devices").map { d ->
                val e = d.optJSONObject("energy")?.let { e ->
                    Energy(e.dblOrNull("power"), e.dblOrNull("today"), e.dblOrNull("yesterday"), e.dblOrNull("total"),
                        e.dblOrNull("voltage"), e.dblOrNull("current"), e.dblOrNull("factor"))
                }
                val dd = d.optJSONArray("days") ?: JSONArray()
                EnergyDevice(d.getInt("id"), d.str("name"), d.str("room"), d.optBoolean("online"), e,
                    (0 until dd.length()).map { dd.getDouble(it) }, d.optDouble("total", 0.0))
            },
            total = o.optDouble("total", 0.0), power = o.optDouble("power", 0.0),
        )
    }

    fun log(o: JSONObject) = LogEntry(o.optLong("id"), o.str("at"), o.intOrNull("device_id"), o.str("text"))

    fun schedule(o: JSONObject) = Schedule(
        o.getInt("id"), o.str("name"), o.getInt("device_id"), o.str("device_name"), o.str("command"), o.str("value"),
        o.str("action"), o.str("time"), o.str("days"), o.str("days_text"), o.optBoolean("enabled"), o.strOrNull("last_run"),
    )
}
