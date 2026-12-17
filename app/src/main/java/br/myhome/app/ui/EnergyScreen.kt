package br.myhome.app.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import br.myhome.app.api.EnergyReport
import kotlinx.coroutines.launch

/** Energia: consumo por dia e por aparelho (os que medem energia). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EnergyScreen(app: MyHomeApp, onOpen: (Int) -> Unit) {
    val repo = app.repo
    var days by rememberSaveable { mutableStateOf(7) }
    var report by remember { mutableStateOf<EnergyReport?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    suspend fun load() {
        loading = true
        repo.call { it.energy(days) }.onSuccess { report = it; error = null }.onFailure { error = it.message }
        loading = false
    }
    LaunchedEffect(days) { load() }

    PullToRefreshBox(
        isRefreshing = loading && report != null,
        onRefresh = { scope.launch { load() } },
        modifier = Modifier.fillMaxSize(),
    ) {
        val r = report
        if (r == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                if (error != null) EmptyMessage("Não foi possível carregar", error) else CircularProgressIndicator()
            }
            return@PullToRefreshBox
        }
        LazyColumn(contentPadding = ListPadding, verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxSize()) {
            item {
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(7 to "7 dias", 14 to "14 dias", 30 to "30 dias").forEach { (n, label) ->
                        FilterChip(days == n, onClick = { days = n }, label = { Text(label) })
                    }
                }
            }
            if (r.devices.isEmpty()) {
                item { EmptyMessage("Nenhum aparelho mede energia", "Aparelhos Tasmota com medição (ENERGY) aparecem aqui.") }
                return@LazyColumn
            }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Stat("Agora", "${nf(r.power, 0)} W", Modifier.weight(1f))
                    Stat("Hoje", "${nf(r.devices.sumOf { it.energy?.today ?: 0.0 }, 2)} kWh", Modifier.weight(1f))
                    Stat("Período", "${nf(r.total, 1)} kWh", Modifier.weight(1f))
                }
            }
            item {
                AppCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp)) {
                        Text("Consumo por dia", fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.height(8.dp))
                        val perDay = r.days.indices.map { i -> r.devices.sumOf { it.days.getOrElse(i) { 0.0 } } }
                        BarChart(r.days, perDay, "kWh", EnergyOrange, Modifier.fillMaxWidth().height(200.dp))
                    }
                }
            }
            items(r.devices.sortedByDescending { it.total }, key = { it.id }) { d ->
                AppCard(Modifier.fillMaxWidth(), onClick = { onOpen(d.id) }) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                OnlineDot(d.online)
                                Spacer(Modifier.width(8.dp))
                                Text(d.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                            val e = d.energy
                            val info = listOfNotNull(
                                d.room.takeIf { it.isNotBlank() },
                                e?.power?.let { "${nf(it, 0)} W agora" },
                                e?.today?.let { "hoje ${nf(it, 2)} kWh" },
                            )
                            Text(info.joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text("${nf(d.total, 2)} kWh", fontWeight = FontWeight.SemiBold, color = EnergyOrange)
                    }
                }
            }
        }
    }
}

@Composable
fun Stat(label: String, value: String, modifier: Modifier = Modifier) {
    AppCard(modifier) {
        Column(Modifier.padding(12.dp)) {
            Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, maxLines = 1)
        }
    }
}
