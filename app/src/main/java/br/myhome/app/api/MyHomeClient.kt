package br.myhome.app.api

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** Erro devolvido pelo servidor ({"error": "..."}) com o código HTTP. */
class ApiException(val code: Int, message: String) : IOException(message)

/**
 * Cliente da API do servidor MyHome. Autentica com uma chave de API ("Authorization: Bearer"),
 * obtida em [login] com usuário e senha.
 */
class MyHomeClient(baseUrl: String, private val apiKey: String = "") {

    val base: String = normalize(baseUrl)

    fun ping(): JSONObject = JSONObject(call("GET", "/api/ping"))

    fun me(): User = Json.user(JSONObject(call("GET", "/api/me")))

    /** Aparelhos, cômodos e estado do MQTT. */
    fun devices(): Triple<List<Device>, List<Room>, Boolean> {
        val o = JSONObject(call("GET", "/api/devices"))
        val devs = o.getJSONArray("devices")
        val rooms = o.getJSONArray("rooms")
        return Triple(
            (0 until devs.length()).map { Json.device(devs.getJSONObject(it)) },
            (0 until rooms.length()).map { Json.room(rooms.getJSONObject(it)) },
            o.optBoolean("mqtt", true),
        )
    }

    fun device(id: Int): Device = Json.device(JSONObject(call("GET", "/api/devices/$id")))

    fun power(id: Int, relay: Int, state: String) {
        call("POST", "/api/devices/$id/power", JSONObject().put("relay", relay).put("state", state))
    }

    fun light(id: Int, dimmer: Int? = null, color: String? = null, ct: Int? = null, white: Int? = null) {
        val body = JSONObject()
        dimmer?.let { body.put("dimmer", it) }
        color?.let { body.put("color", it) }
        ct?.let { body.put("ct", it) }
        white?.let { body.put("white", it) }
        call("POST", "/api/devices/$id/light", body)
    }

    fun shutter(id: Int, index: Int, position: Int? = null, action: String? = null) {
        val body = JSONObject().put("index", index)
        position?.let { body.put("position", it) }
        action?.let { body.put("action", it) }
        call("POST", "/api/devices/$id/shutter", body)
    }

    /** Muda uma propriedade de um aparelho LG ThinQ (valor como o servidor mostra: texto, número ou booleano). */
    fun setProperty(id: Int, property: String, value: Any) {
        call("POST", "/api/devices/$id/property", JSONObject().put("id", property).put("value", value))
    }

    fun command(id: Int, command: String) {
        call("POST", "/api/devices/$id/command", JSONObject().put("command", command))
    }

    fun refresh(id: Int) {
        call("POST", "/api/devices/$id/refresh", JSONObject())
    }

    fun historyKeys(id: Int): List<HistoryKey> {
        val arr = JSONObject(call("GET", "/api/devices/$id/history")).optJSONArray("keys") ?: JSONArray()
        return (0 until arr.length()).map { Json.historyKey(arr.getJSONObject(it)) }
    }

    fun history(id: Int, key: String, hours: Int): History =
        Json.history(JSONObject(call("GET", "/api/devices/$id/history?key=${enc(key)}&hours=$hours")))

    fun energy(days: Int): EnergyReport = Json.energy(JSONObject(call("GET", "/api/energy?days=$days")))

    fun logbook(limit: Int = 100, deviceId: Int? = null, before: Long? = null): List<LogEntry> {
        val q = "/api/logbook?limit=$limit" + (deviceId?.let { "&device_id=$it" } ?: "") + (before?.let { "&before=$it" } ?: "")
        val arr = JSONObject(call("GET", q)).optJSONArray("entries") ?: JSONArray()
        return (0 until arr.length()).map { Json.log(arr.getJSONObject(it)) }
    }

    fun schedules(): List<Schedule> {
        val arr = JSONObject(call("GET", "/api/schedules")).optJSONArray("schedules") ?: JSONArray()
        return (0 until arr.length()).map { Json.schedule(arr.getJSONObject(it)) }
    }

    fun setScheduleEnabled(id: Int, enabled: Boolean) {
        call("PATCH", "/api/schedules/$id", JSONObject().put("enabled", enabled))
    }

    fun deleteSchedule(id: Int) {
        call("DELETE", "/api/schedules/$id")
    }

    fun logout() {
        call("POST", "/api/logout", JSONObject())
    }

    /** Conexão de eventos ao vivo (Server-Sent Events): chama [onEvent] para cada evento até a conexão cair. */
    fun events(onOpen: () -> Unit, onEvent: (type: String, data: String) -> Unit, isActive: () -> Boolean) {
        val conn = open("GET", "/api/events")
        conn.readTimeout = 70_000 // o servidor manda um ping a cada 25 s
        conn.setRequestProperty("Accept", "text/event-stream")
        try {
            val code = conn.responseCode
            if (code !in 200..299) throw error(conn, code)
            onOpen()
            val parser = SseParser(onEvent)
            BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8)).use { reader ->
                while (isActive()) {
                    val line = reader.readLine() ?: break
                    parser.feed(line)
                }
            }
        } finally {
            conn.disconnect()
        }
    }

    // ------------------------------------------------------------------ HTTP

    private fun open(method: String, path: String): HttpURLConnection {
        val conn = URL(base + path).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 8_000
        conn.readTimeout = 15_000
        conn.setRequestProperty("Accept", "application/json")
        if (apiKey.isNotBlank()) conn.setRequestProperty("Authorization", "Bearer ${apiKey.trim()}")
        return conn
    }

    private fun call(method: String, path: String, body: JSONObject? = null): String {
        val conn = open(method, path)
        try {
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = conn.responseCode
            if (code !in 200..299) throw error(conn, code)
            return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    private fun error(conn: HttpURLConnection, code: Int): ApiException {
        val text = runCatching { conn.errorStream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } }.getOrNull().orEmpty()
        val msg = runCatching { JSONObject(text).optString("error") }.getOrNull().orEmpty()
        return ApiException(code, msg.ifBlank {
            when (code) {
                401 -> "não autenticado"
                403 -> "sem permissão"
                404 -> "não encontrado"
                else -> "erro $code do servidor"
            }
        })
    }

    companion object {
        /** Usuário e senha -> chave de API nova (guardada no aparelho) e o usuário. */
        fun login(baseUrl: String, username: String, password: String, deviceName: String): Pair<String, User> {
            val client = MyHomeClient(baseUrl)
            val o = JSONObject(client.call("POST", "/api/login",
                JSONObject().put("username", username).put("password", password).put("device_name", deviceName)))
            return o.getString("key") to Json.user(o.getJSONObject("user"))
        }

        /** "192.168.1.3:8099" -> "http://192.168.1.3:8099" (sem barra no fim). */
        fun normalize(url: String): String {
            var u = url.trim().trimEnd('/')
            if (u.isNotEmpty() && !u.startsWith("http://") && !u.startsWith("https://")) u = "http://$u"
            return u
        }

        private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")
    }
}

/** Interpreta as linhas de um fluxo Server-Sent Events (event:, data:, linha vazia encerra o evento). */
class SseParser(private val onEvent: (type: String, data: String) -> Unit) {
    private var type = ""
    private val data = StringBuilder()

    fun feed(line: String) {
        when {
            line.isEmpty() -> {
                if (data.isNotEmpty()) onEvent(type.ifEmpty { "message" }, data.toString())
                type = ""
                data.setLength(0)
            }
            line.startsWith(":") -> Unit // comentário (ping)
            line.startsWith("event:") -> type = line.substring(6).trim()
            line.startsWith("data:") -> {
                if (data.isNotEmpty()) data.append('\n')
                data.append(line.substring(5).removePrefix(" "))
            }
        }
    }
}
