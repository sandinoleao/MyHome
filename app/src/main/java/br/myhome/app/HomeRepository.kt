package br.myhome.app

import br.myhome.app.api.ApiException
import br.myhome.app.api.Device
import br.myhome.app.api.Json
import br.myhome.app.api.LogEntry
import br.myhome.app.api.MyHomeClient
import br.myhome.app.api.Room
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Estado compartilhado do app: aparelhos e cômodos do servidor, mantidos atualizados pelos eventos
 * ao vivo (/api/events) enquanto o app está aberto.
 */
class HomeRepository(private val settings: AppSettings) {

    enum class Link { Offline, Connecting, Live }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val _devices = MutableStateFlow<List<Device>>(emptyList())
    private val _rooms = MutableStateFlow<List<Room>>(emptyList())
    private val _mqtt = MutableStateFlow(true)
    private val _link = MutableStateFlow(Link.Offline)
    private val _error = MutableStateFlow<String?>(null)
    private val _loaded = MutableStateFlow(false)
    private val _log = MutableSharedFlow<LogEntry>(extraBufferCapacity = 64)
    private val _signedOut = MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    val devices: StateFlow<List<Device>> = _devices.asStateFlow()
    val rooms: StateFlow<List<Room>> = _rooms.asStateFlow()
    val mqtt: StateFlow<Boolean> = _mqtt.asStateFlow()
    val link: StateFlow<Link> = _link.asStateFlow()
    /** Último erro ao falar com o servidor (null quando tudo certo). */
    val error: StateFlow<String?> = _error.asStateFlow()
    val loaded: StateFlow<Boolean> = _loaded.asStateFlow()
    /** Novas entradas do diário, ao vivo. */
    val log: SharedFlow<LogEntry> = _log.asSharedFlow()
    /** A chave deixou de valer (revogada no servidor): o app volta para a tela de entrada. */
    val signedOut: SharedFlow<Unit> = _signedOut.asSharedFlow()

    private var liveJob: Job? = null

    fun client(): MyHomeClient = MyHomeClient(settings.serverUrl, settings.apiKey)

    /** Executa uma chamada à API fora da thread principal; erro 401 encerra a sessão. */
    suspend fun <T> call(block: (MyHomeClient) -> T): Result<T> = withContext(Dispatchers.IO) {
        runCatching { block(client()) }.onFailure { e ->
            if (e is ApiException && e.code == 401 && settings.loggedIn) {
                settings.clearSession()
                _signedOut.tryEmit(Unit)
            }
        }
    }

    suspend fun reload(): Result<Unit> = call { it.devices() }.map { (devs, rooms, mqtt) ->
        _devices.value = devs
        _rooms.value = rooms
        _mqtt.value = mqtt
        _loaded.value = true
        _error.value = null
    }.onFailure { _error.value = it.message ?: it.javaClass.simpleName }

    /** Liga os eventos ao vivo (com o app na frente). Reconecta sozinho, com espera crescente. */
    fun startLive() {
        if (liveJob?.isActive == true || !settings.loggedIn) return
        liveJob = scope.launch {
            var wait = 1_000L
            while (isActive && settings.loggedIn) {
                _link.value = Link.Connecting
                reload()
                runCatching {
                    client().events(
                        onOpen = { _link.value = Link.Live; wait = 1_000L },
                        onEvent = ::onEvent,
                        isActive = { isActive },
                    )
                }.onFailure { e ->
                    if (e is ApiException && e.code == 401) {
                        settings.clearSession()
                        _signedOut.tryEmit(Unit)
                        return@launch
                    }
                }
                _link.value = Link.Offline
                if (!isActive) break
                delay(wait)
                wait = (wait * 2).coerceAtMost(30_000L)
            }
        }
    }

    fun stopLive() {
        liveJob?.cancel()
        liveJob = null
        _link.value = Link.Offline
    }

    private fun onEvent(type: String, data: String) {
        val o = runCatching { JSONObject(data) }.getOrNull() ?: return
        when (type) {
            "hello" -> _mqtt.value = o.optBoolean("mqtt", true)
            "mqtt" -> _mqtt.value = o.optBoolean("connected", true)
            "device" -> o.optJSONObject("device")?.let { Json.device(it) }?.let(::upsert)
            "removed" -> o.optInt("id", -1).let { id -> _devices.update { list -> list.filterNot { it.id == id } } }
            "log" -> _log.tryEmit(Json.log(o))
        }
    }

    /** Atualiza (ou acrescenta) um aparelho na lista, mantendo a ordem por nome. */
    fun upsert(d: Device) {
        _devices.update { list ->
            (list.filterNot { it.id == d.id } + d).sortedBy { it.name.lowercase() }
        }
    }

    fun signOut() {
        val client = client()
        stopLive()
        scope.launch { runCatching { client.logout() } }
        settings.clearSession()
        _devices.value = emptyList()
        _rooms.value = emptyList()
        _loaded.value = false
    }
}
