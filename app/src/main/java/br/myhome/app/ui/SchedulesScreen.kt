package br.myhome.app.ui

import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import br.myhome.app.MyHomeApp
import br.myhome.app.api.Schedule
import kotlinx.coroutines.launch

/** Agendamentos (o servidor executa). Administradores ligam, desligam e apagam; criar é pela página. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SchedulesScreen(app: MyHomeApp, onOpen: (Int) -> Unit) {
    val repo = app.repo
    val admin = app.settings.isAdmin
    var list by remember { mutableStateOf<List<Schedule>?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var deleting by remember { mutableStateOf<Schedule?>(null) }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current

    suspend fun load() {
        loading = true
        repo.call { it.schedules() }.onSuccess { list = it; error = null }.onFailure { error = it.message }
        loading = false
    }
    LaunchedEffect(Unit) { load() }
    val fail = { e: Throwable -> Toast.makeText(ctx, "Não foi possível salvar: ${e.message}", Toast.LENGTH_SHORT).show() }

    PullToRefreshBox(
        isRefreshing = loading && list != null,
        onRefresh = { scope.launch { load() } },
        modifier = Modifier.fillMaxSize(),
    ) {
        val items = list
        if (items == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                if (error != null) EmptyMessage("Não foi possível carregar", error) else CircularProgressIndicator()
            }
            return@PullToRefreshBox
        }
        LazyColumn(contentPadding = ListPadding, verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxSize()) {
            if (items.isEmpty()) {
                item {
                    EmptyMessage("Nenhum agendamento",
                        if (admin) "Crie agendamentos na página do servidor (Agendamentos)." else null)
                }
            }
            items(items, key = { it.id }) { s ->
                AppCard(Modifier.fillMaxWidth(), onClick = { onOpen(s.deviceId) }) {
                    Row(Modifier.padding(start = 14.dp, end = 6.dp, top = 10.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(s.time, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold,
                            color = if (s.enabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                        Column(Modifier.weight(1f).padding(horizontal = 14.dp)) {
                            Text(s.name.ifBlank { s.action }, fontWeight = FontWeight.SemiBold)
                            Text("${s.deviceName} · ${s.daysText}", style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            if (s.name.isNotBlank()) Text(s.action, style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Switch(s.enabled, enabled = admin, onCheckedChange = { on ->
                            list = list?.map { if (it.id == s.id) it.copy(enabled = on) else it }
                            scope.launch {
                                repo.call { it.setScheduleEnabled(s.id, on) }.onFailure { fail(it); load() }
                            }
                        })
                        if (admin) IconButton(onClick = { deleting = s }) { Icon(Icons.Filled.Delete, "Apagar") }
                    }
                }
            }
        }
    }

    deleting?.let { s ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Apagar agendamento?") },
            text = { Text("${s.time} · ${s.action} · ${s.deviceName}") },
            confirmButton = {
                TextButton(onClick = {
                    deleting = null
                    scope.launch { repo.call { it.deleteSchedule(s.id) }.onFailure { fail(it) }; load() }
                }) { Text("Apagar", color = DangerRed) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("Cancelar") } },
        )
    }
}
