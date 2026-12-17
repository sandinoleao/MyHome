package br.myhome.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import br.myhome.app.MyHomeApp
import br.myhome.app.api.LogEntry
import kotlinx.coroutines.launch

private const val PAGE = 100

/** Diário: tudo o que aconteceu, agrupado por dia, com as novidades chegando ao vivo. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LogbookScreen(app: MyHomeApp, onOpen: (Int) -> Unit) {
    val repo = app.repo
    val entries = remember { mutableStateListOf<LogEntry>() }
    var loading by remember { mutableStateOf(true) }
    var more by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    suspend fun load(before: Long? = null) {
        loading = true
        repo.call { it.logbook(PAGE, before = before) }
            .onSuccess { page ->
                if (before == null) entries.clear()
                entries += page.filter { n -> entries.none { it.id == n.id } }
                more = page.size >= PAGE
                error = null
            }
            .onFailure { error = it.message }
        loading = false
    }

    LaunchedEffect(Unit) { load() }
    LaunchedEffect(Unit) {
        repo.log.collect { e -> if (entries.none { it.id == e.id }) entries.add(0, e) }
    }

    PullToRefreshBox(
        isRefreshing = loading && entries.isNotEmpty(),
        onRefresh = { scope.launch { load() } },
        modifier = Modifier.fillMaxSize(),
    ) {
        if (entries.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                when {
                    loading -> CircularProgressIndicator()
                    error != null -> EmptyMessage("Não foi possível carregar o diário", error)
                    else -> EmptyMessage("Nada no diário ainda")
                }
            }
            return@PullToRefreshBox
        }
        LogList(entries, onOpen, Modifier.fillMaxSize()) {
            if (more) {
                TextButton(onClick = { scope.launch { load(entries.last().id) } }, enabled = !loading,
                    modifier = Modifier.fillMaxWidth()) { Text("Carregar mais") }
            }
        }
    }
}

/** Lista do diário agrupada por dia; também usada (curta) na página do aparelho. */
@Composable
fun LogList(entries: List<LogEntry>, onOpen: ((Int) -> Unit)?, modifier: Modifier, footer: @Composable () -> Unit = {}) {
    val groups = entries.groupBy { formatDay(it.at) }
    LazyColumn(modifier, contentPadding = ListPadding, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((day, list) in groups) {
            item(key = "d$day") {
                Text(day, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(start = 4.dp, top = 8.dp))
            }
            item(key = "g$day") {
                AppCard(Modifier.fillMaxWidth()) {
                    list.forEachIndexed { i, e ->
                        if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
                        LogRow(e, onOpen)
                    }
                }
            }
        }
        item { footer() }
    }
}

@Composable
fun LogRow(e: LogEntry, onOpen: ((Int) -> Unit)?) {
    val id = e.deviceId
    val click = if (onOpen != null && id != null) Modifier.clickable { onOpen(id) } else Modifier
    Row(click.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp)) {
        Text(formatTime(e.at), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.widthIn(min = 48.dp).padding(top = 2.dp))
        Column(Modifier.weight(1f)) { Text(e.text, style = MaterialTheme.typography.bodyMedium) }
    }
}
