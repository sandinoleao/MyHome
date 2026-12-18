package br.myhome.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import br.myhome.app.MyHomeApp
import br.myhome.app.api.Device
import kotlinx.coroutines.launch

/** Lista de aparelhos com busca (como "Dispositivos" no Home Assistant). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DevicesScreen(app: MyHomeApp, onOpen: (Int) -> Unit) {
    val repo = app.repo
    val devices by repo.devices.collectAsState()
    var query by rememberSaveable { mutableStateOf("") }
    var showHidden by rememberSaveable { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    val q = query.trim().lowercase()
    val list = devices.filter { d ->
        (showHidden || !d.hidden) &&
            (q.isEmpty() || listOf(d.name, d.topic, d.room, d.ip, d.model).any { it.lowercase().contains(q) })
    }
    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = { scope.launch { refreshing = true; repo.reload(); refreshing = false } },
        modifier = Modifier.fillMaxSize(),
    ) {
        LazyColumn(contentPadding = ListPadding, verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxSize()) {
            item {
                OutlinedTextField(
                    query, { query = it }, placeholder = { Text("Buscar aparelho") }, singleLine = true,
                    leadingIcon = { Icon(Icons.Filled.Search, null) }, modifier = Modifier.fillMaxWidth(),
                )
            }
            if (devices.any { it.hidden }) {
                item {
                    FilterChip(showHidden, onClick = { showHidden = !showHidden },
                        label = { Text("Mostrar ignorados (${devices.count { it.hidden }})") },
                        leadingIcon = { Icon(Icons.Filled.VisibilityOff, null) })
                }
            }
            if (list.isEmpty()) item { EmptyMessage(if (devices.isEmpty()) "Nenhum aparelho ainda" else "Nada encontrado") }
            items(list, key = { it.id }) { d -> DeviceRow(d) { onOpen(d.id) } }
        }
    }
}

@Composable
private fun DeviceRow(d: Device, onClick: () -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    AppCard(Modifier.fillMaxWidth(), onClick = onClick) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(iconFor(deviceIcon(d)), null, tint = if (d.online) MaterialTheme.colorScheme.primary else muted)
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(d.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                val parts = listOf(d.room, d.model, d.ip).filter { it.isNotBlank() }
                Text(parts.joinToString(" · ").ifEmpty { d.topic }, style = MaterialTheme.typography.bodySmall, color = muted,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.width(8.dp))
            Column(horizontalAlignment = Alignment.End) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OnlineDot(d.online)
                    Spacer(Modifier.width(6.dp))
                    Text(if (d.online) "Online" else "Offline", style = MaterialTheme.typography.bodySmall)
                }
                if (d.hidden) Text("Ignorado", style = MaterialTheme.typography.labelSmall, color = muted)
                else if (!d.online) Text(ago(d.lastSeen), style = MaterialTheme.typography.labelSmall, color = muted)
            }
        }
    }
}

/** Ícone do aparelho pelo tipo. */
fun deviceIcon(d: Device): String = when (d.kind) {
    "light" -> "lightbulb"
    "switch" -> "plug"
    "shutter" -> "shutter"
    "sensor" -> d.sensors.firstOrNull()?.icon ?: "devices"
    "appliance" -> d.icon.ifBlank { "appliance" }
    else -> "devices"
}
