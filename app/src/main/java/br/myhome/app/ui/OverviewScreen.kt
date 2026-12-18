package br.myhome.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Power
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.WifiOff
import androidx.compose.material3.AssistChip
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import android.widget.Toast
import br.myhome.app.MyHomeApp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Visão geral: cartões por cômodo, como na página (e no Home Assistant). */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun OverviewScreen(app: MyHomeApp, onOpen: (Int) -> Unit) {
    val repo = app.repo
    val devices by repo.devices.collectAsState()
    val rooms by repo.rooms.collectAsState()
    val loaded by repo.loaded.collectAsState()
    val error by repo.error.collectAsState()
    var refreshing by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val actions = rememberActions(app)

    LaunchedEffect(Unit) { if (!loaded) repo.reload() }

    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = { scope.launch { refreshing = true; repo.reload(); refreshing = false } },
        modifier = Modifier.fillMaxSize(),
    ) {
        val visible = devices.filter { !it.hidden }
        if (!loaded) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                if (error != null) EmptyMessage("Sem conexão com o servidor", error)
                else CircularProgressIndicator()
            }
            return@PullToRefreshBox
        }
        val ents = visible.flatMap(::entities)
        val groups = rooms.map { r -> r.name to visible.filter { it.roomId == r.id } } +
            listOf((if (rooms.isEmpty()) "" else "Sem cômodo") to visible.filter { it.roomId == null })
        LazyVerticalGrid(
            columns = GridCells.Adaptive(160.dp),
            contentPadding = ListPadding,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            if (visible.isEmpty()) {
                item(span = { GridItemSpan(maxLineSpan) }) {
                    EmptyMessage("Nenhum aparelho ainda",
                        "Configure o MQTT dos seus Tasmota para o broker do MyHome ou adicione um aparelho por IP na página do servidor.")
                }
            } else {
                // Resumo (como os "badges" do Home Assistant)
                item(span = { GridItemSpan(maxLineSpan) }) {
                    val lightsOn = ents.count { it.kind == "light" && it.on && it.device.online }
                    val switches = ents.filter { it.kind == "switch" || (it.kind == "appliance" && it.relay != null) }
                    val power = visible.sumOf { d -> if (d.online) d.energy?.power ?: 0.0 else 0.0 }
                    val offline = visible.count { !it.online }
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AssistChip(onClick = {}, label = { Text(if (lightsOn == 1) "1 luz acesa" else "$lightsOn luzes acesas") },
                            leadingIcon = { Icon(Icons.Filled.Lightbulb, null, Modifier.size(18.dp)) })
                        if (switches.isNotEmpty()) {
                            val on = switches.count { it.on && it.device.online }
                            AssistChip(onClick = {}, label = { Text(if (on == 1) "1 ligado" else "$on ligados") },
                                leadingIcon = { Icon(Icons.Filled.Power, null, Modifier.size(18.dp)) })
                        }
                        if (visible.any { it.energy != null }) {
                            AssistChip(onClick = {}, label = { Text("${nf(power, 0)} W") },
                                leadingIcon = { Icon(Icons.Filled.Bolt, null, Modifier.size(18.dp)) })
                        }
                        if (offline > 0) {
                            AssistChip(onClick = {}, label = { Text("$offline offline") },
                                leadingIcon = { Icon(Icons.Filled.WifiOff, null, Modifier.size(18.dp), tint = WarnAmber) })
                        }
                    }
                }
                for ((name, devs) in groups) {
                    if (devs.isEmpty()) continue
                    if (name.isNotEmpty()) {
                        item(span = { GridItemSpan(maxLineSpan) }) {
                            Text(name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                                modifier = Modifier.padding(start = 4.dp, top = 8.dp))
                        }
                    }
                    items(devs.flatMap(::entities), key = { it.id }) { e ->
                        Tile(e, actions, onOpen = { onOpen(e.device.id) })
                    }
                }
            }
        }
    }
}

/** Ações dos cartões (com aviso de erro e o ícone "ocupado" enquanto o aparelho não responde). */
class TileActions(
    val busy: SnapshotStateMap<String, Boolean>,
    val power: (Entity) -> Unit,
    val shutter: (Entity, String) -> Unit,
)

@Composable
fun rememberActions(app: MyHomeApp): TileActions {
    val busy = remember { mutableStateMapOf<String, Boolean>() }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    return remember {
        val fail = { e: Throwable -> Toast.makeText(ctx, "Não foi possível enviar: ${e.message}", Toast.LENGTH_SHORT).show() }
        TileActions(
            busy = busy,
            power = { e ->
                val relay = e.relay
                if (relay != null) {
                    busy[e.id] = true
                    scope.launch {
                        app.repo.call { it.power(e.device.id, relay, "TOGGLE") }.onFailure { fail(it) }
                        delay(4000)
                        busy.remove(e.id)
                    }
                }
            },
            shutter = { e, action ->
                val idx = e.shutter
                if (idx != null) scope.launch {
                    app.repo.call { it.shutter(e.device.id, idx, action = action) }.onFailure { fail(it) }
                }
            },
        )
    }
}

@Composable
fun Tile(e: Entity, actions: TileActions, onOpen: () -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val color = entityColor(e.kind, e.on, e.device.online, muted)
    val busy = actions.busy[e.id] == true && e.relay != null
    // Quando o estado muda, o aparelho respondeu: o ícone deixa de piscar.
    LaunchedEffect(e.on) { if (e.relay != null) actions.busy.remove(e.id) }
    AppCard(Modifier.fillMaxWidth().alpha(if (e.device.online) 1f else 0.6f), onClick = onOpen) {
        Row(Modifier.padding(12.dp).heightIn(min = 42.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(42.dp).clip(CircleShape).background(color.copy(alpha = 0.16f))
                    .then(if (e.relay != null && e.device.online) Modifier.clickable { actions.power(e) } else Modifier),
                contentAlignment = Alignment.Center,
            ) {
                if (busy) CircularProgressIndicator(Modifier.size(22.dp), color = color, strokeWidth = 2.dp)
                else Icon(iconFor(e.icon), contentDescription = if (e.relay != null) "Ligar/desligar ${e.name}" else null, tint = color)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(e.name, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(if (e.device.online) e.state else "Indisponível", style = MaterialTheme.typography.bodySmall,
                    color = muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        if (e.shutter != null && e.device.online) {
            Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 6.dp, bottom = 4.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
                IconButton(onClick = { actions.shutter(e, "open") }) { Icon(Icons.Filled.KeyboardArrowUp, "Abrir") }
                IconButton(onClick = { actions.shutter(e, "stop") }) { Icon(Icons.Filled.Stop, "Parar") }
                IconButton(onClick = { actions.shutter(e, "close") }) { Icon(Icons.Filled.KeyboardArrowDown, "Fechar") }
            }
        }
    }
}
