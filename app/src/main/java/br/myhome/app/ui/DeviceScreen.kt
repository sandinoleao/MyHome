package br.myhome.app.ui

import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.OpenInBrowser
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.ExposedDropdownMenuDefaults
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.MenuAnchorType
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import br.myhome.app.MyHomeApp
import br.myhome.app.api.Device
import br.myhome.app.api.History
import br.myhome.app.api.HistoryKey
import br.myhome.app.api.LogEntry
import br.myhome.app.api.MyHomeClient
import br.myhome.app.api.Property
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/** Página do aparelho: controles, medidas, histórico, informações e diário recente. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DeviceScreen(app: MyHomeApp, id: Int, onBack: () -> Unit) {
    val repo = app.repo
    val devices by repo.devices.collectAsState()
    var fetched by remember { mutableStateOf<Device?>(null) }
    var missing by remember { mutableStateOf(false) }
    val dev = devices.firstOrNull { it.id == id } ?: fetched
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    val send: ((MyHomeClient) -> Unit) -> Unit = { block ->
        scope.launch {
            repo.call(block)
                .onFailure { Toast.makeText(ctx, "Não foi possível enviar: ${it.message}", Toast.LENGTH_SHORT).show() }
        }
    }

    LaunchedEffect(id) {
        if (devices.none { it.id == id }) {
            repo.call { it.device(id) }.onSuccess { fetched = it }.onFailure { missing = true }
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(dev?.name ?: "Aparelho", maxLines = 1, overflow = TextOverflow.Ellipsis) },
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Voltar") } },
                actions = {
                    if (dev != null) {
                        IconButton(onClick = {
                            send { it.refresh(id) }
                            Toast.makeText(ctx, "Pedindo o estado ao aparelho…", Toast.LENGTH_SHORT).show()
                        }) { Icon(Icons.Filled.Refresh, "Atualizar") }
                        if (dev.webUrl.isNotBlank()) {
                            IconButton(onClick = {
                                runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(dev.webUrl))) }
                            }) { Icon(Icons.Filled.OpenInBrowser, "Abrir a página do Tasmota") }
                        }
                    }
                },
            )
        },
    ) { padding ->
        Box(Modifier.padding(padding).fillMaxSize()) {
            if (dev == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    if (missing) EmptyMessage("Aparelho não encontrado") else CircularProgressIndicator()
                }
                return@Box
            }
            LazyColumn(contentPadding = ListPadding, verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxSize()) {
                item { StatusLine(dev) }
                if (dev.relays.isNotEmpty() || dev.shutters.isNotEmpty() || dev.properties.any { it.writable }) item { Controls(dev, send) }
                if (dev.sensors.isNotEmpty() || dev.properties.any { !it.writable }) item { Sensors(dev) }
                item { HistoryCard(app, dev) }
                item { Info(dev) }
                item { RecentLog(app, dev) }
            }
        }
    }
}

@Composable
private fun StatusLine(d: Device) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(horizontal = 4.dp)) {
        OnlineDot(d.online)
        Spacer(Modifier.width(8.dp))
        val parts = listOfNotNull(
            if (d.online) "Online" else "Offline · visto ${ago(d.lastSeen)}",
            d.room.takeIf { it.isNotBlank() },
            when (d.source) { "http" -> "HTTP"; "thinq" -> "LG ThinQ"; "smartthings" -> "SmartThings"; else -> "MQTT" },
        )
        Text(parts.joinToString(" · "), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Section(title: String, content: @Composable () -> Unit) {
    AppCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            content()
        }
    }
}

@Composable
private fun Controls(d: Device, send: ((MyHomeClient) -> Unit) -> Unit) {
    Section("Controles") {
        val muted = MaterialTheme.colorScheme.onSurfaceVariant
        for (r in d.relays) {
            val light = d.relayIsLight(r)
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                val lg = d.kind == "appliance"
                val color = entityColor(if (light) "light" else if (lg) "appliance" else "switch", r.on, d.online, muted)
                Icon(iconFor(if (lg) d.icon else if (light) "lightbulb" else "plug"), null, tint = color)
                Spacer(Modifier.width(12.dp))
                Text(r.name, Modifier.weight(1f))
                Switch(r.on, enabled = d.online, onCheckedChange = { on -> send { it.power(d.id, r.index, if (on) "ON" else "OFF") } })
            }
        }
        val l = d.light
        if (l != null) LightControls(d, l, send)
        d.properties.filter { it.writable }.forEachIndexed { i, p ->
            if (i > 0 || d.relays.isNotEmpty()) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            PropertyControl(d, p, send)
        }
        for ((idx, pos) in d.shutters) {
            if (d.relays.isNotEmpty() || idx > 1) HorizontalDivider(Modifier.padding(vertical = 6.dp))
            Text(if (d.shutters.size > 1) "Persiana $idx" else "Persiana", style = MaterialTheme.typography.bodyMedium)
            Row(verticalAlignment = Alignment.CenterVertically) {
                var value by remember(pos) { mutableFloatStateOf((pos ?: 0).toFloat()) }
                Slider(value, { value = it }, valueRange = 0f..100f, enabled = d.online, modifier = Modifier.weight(1f),
                    onValueChangeFinished = { send { it.shutter(d.id, idx, position = value.roundToInt()) } })
                Spacer(Modifier.width(8.dp))
                Text("${value.roundToInt()}%", Modifier.width(44.dp))
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                FilledTonalIconButton(onClick = { send { it.shutter(d.id, idx, action = "open") } }, enabled = d.online) {
                    Icon(Icons.Filled.KeyboardArrowUp, "Abrir")
                }
                FilledTonalIconButton(onClick = { send { it.shutter(d.id, idx, action = "stop") } }, enabled = d.online) {
                    Icon(Icons.Filled.Stop, "Parar")
                }
                FilledTonalIconButton(onClick = { send { it.shutter(d.id, idx, action = "close") } }, enabled = d.online) {
                    Icon(Icons.Filled.KeyboardArrowDown, "Fechar")
                }
            }
        }
    }
}

/** Controle de uma propriedade LG: lista, chave, faixa (slider) ou número. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PropertyControl(d: Device, p: Property, send: ((MyHomeClient) -> Unit) -> Unit) {
    val options = p.options
    when {
        p.type == "boolean" -> Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(p.name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            Switch(p.value == true, enabled = d.online, onCheckedChange = { on -> send { it.setProperty(d.id, p.id, on) } })
        }
        options != null && options.isNotEmpty() -> {
            var expanded by remember { mutableStateOf(false) }
            Text(p.name, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp, bottom = 4.dp))
            ExposedDropdownMenuBox(expanded, { if (d.online) expanded = it }) {
                OutlinedTextField(
                    options.firstOrNull { it.value == p.value }?.label ?: p.text, {}, readOnly = true, singleLine = true,
                    enabled = d.online, trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded) },
                    modifier = Modifier.fillMaxWidth().menuAnchor(MenuAnchorType.PrimaryNotEditable),
                )
                androidx.compose.material3.DropdownMenu(expanded, { expanded = false }) {
                    for (o in options) DropdownMenuItem(text = { Text(o.label) }, onClick = {
                        expanded = false
                        if (o.value != p.value) send { it.setProperty(d.id, p.id, o.value) }
                    })
                }
            }
        }
        p.type == "range" && p.min != null && p.max != null && p.max > p.min -> {
            val step = (p.step ?: 1.0).takeIf { it > 0 } ?: 1.0
            val current = (p.value as? Number)?.toDouble() ?: p.min
            var v by remember(current) { mutableFloatStateOf(current.toFloat()) }
            val snapped = propSnap(v.toDouble(), p.min, step)
            Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
                Text(p.name, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
                Text(propNumber(snapped, p.unit), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val steps = (((p.max - p.min) / step).roundToInt() - 1).coerceIn(0, 200)
            Slider(v, { v = it }, valueRange = p.min.toFloat()..p.max.toFloat(), steps = steps, enabled = d.online,
                onValueChangeFinished = {
                    val n = propSnap(v.toDouble(), p.min, step)
                    if (n != current) send { it.setProperty(d.id, p.id, propValue(n)) }
                })
        }
        else -> Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            var text by remember(p.value) { mutableStateOf(p.value?.let { if (it is Number) propValue(it.toDouble()).toString() else it.toString() } ?: "") }
            Text(p.name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            OutlinedTextField(text, { text = it }, singleLine = true, enabled = d.online, modifier = Modifier.width(120.dp),
                suffix = if (p.unit.isNotBlank()) ({ Text(p.unit) }) else null)
            androidx.compose.material3.TextButton(enabled = d.online, onClick = {
                val n = text.replace(',', '.').toDoubleOrNull()
                val value: Any = if (p.type == "range" || p.type == "number") n?.let { propValue(it) } ?: return@TextButton else text
                send { it.setProperty(d.id, p.id, value) }
            }) { Text("OK") }
        }
    }
}

/** Arredonda ao passo da faixa (ex.: 18 a 30 de 0,5 em 0,5). */
fun propSnap(v: Double, min: Double, step: Double): Double = min + Math.round((v - min) / step) * step

/** Número inteiro vai como inteiro para a LG ("24", não "24.0"). */
fun propValue(n: Double): Number = if (n == Math.floor(n) && kotlin.math.abs(n) < 1e9) n.toLong() else n

fun propNumber(n: Double, unit: String): String = nf(n, if (n == Math.floor(n)) 0 else 1) + unit

private val SWATCHES = listOf("FF0000", "FF8000", "FFD000", "00C000", "00C0FF", "0040FF", "8000FF", "FF00A0", "FFFFFF")

@Composable
private fun LightControls(d: Device, l: br.myhome.app.api.Light, send: ((MyHomeClient) -> Unit) -> Unit) {
    if ("dimmer" in l.caps) {
        LabeledSlider("Brilho", l.dimmer ?: 0, 0..100, "%", d.online) { v -> send { it.light(d.id, dimmer = v) } }
    }
    if ("ct" in l.caps) {
        // CT do Tasmota: 153 (frio) a 500 (quente)
        LabeledSlider("Temperatura de cor", l.ct ?: 326, 153..500, "", d.online, format = { ctLabel(it) }) { v ->
            send { it.light(d.id, ct = v) }
        }
    }
    if ("white" in l.caps) {
        LabeledSlider("Branco", l.white ?: 0, 0..100, "%", d.online) { v -> send { it.light(d.id, white = v) } }
    }
    if ("color" in l.caps) {
        Text("Cor", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
        val current = l.color?.removePrefix("#")?.uppercase()
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for (hex in SWATCHES) {
                val c = Color(("FF$hex").toLong(16))
                val selected = current == hex
                Box(
                    Modifier.size(34.dp)
                        .border(if (selected) 3.dp else 1.dp, if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant, CircleShape)
                        .padding(3.dp).background(c, CircleShape)
                        .clickable(enabled = d.online) { send { it.light(d.id, color = hex) } },
                )
            }
        }
        val hue = current?.let { hexToHue(it) } ?: 0f
        var h by remember(hue) { mutableFloatStateOf(hue) }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(22.dp).background(Color.hsv(h, 1f, 1f), CircleShape))
            Spacer(Modifier.width(10.dp))
            Slider(h, { h = it }, valueRange = 0f..359f, enabled = d.online, modifier = Modifier.weight(1f),
                onValueChangeFinished = { send { it.light(d.id, color = hueToHex(h)) } })
        }
    }
}

@Composable
private fun LabeledSlider(
    label: String, value: Int, range: IntRange, unit: String, enabled: Boolean,
    format: (Int) -> String = { "$it$unit" }, onChange: (Int) -> Unit,
) {
    var v by remember(value) { mutableFloatStateOf(value.toFloat()) }
    Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
        Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        Text(format(v.roundToInt()), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    Slider(v, { v = it }, valueRange = range.first.toFloat()..range.last.toFloat(), enabled = enabled,
        onValueChangeFinished = { onChange(v.roundToInt()) })
}

/** Temperatura de cor do Tasmota (mired) em Kelvin aproximado. */
fun ctLabel(mired: Int): String = "${(1_000_000 / mired.coerceAtLeast(1) / 100) * 100} K"

fun hueToHex(h: Float): String {
    val c = android.graphics.Color.HSVToColor(floatArrayOf(h, 1f, 1f))
    return String.format("%06X", c and 0xFFFFFF)
}

fun hexToHue(hex: String): Float? {
    val v = hex.toLongOrNull(16) ?: return null
    val hsv = FloatArray(3)
    android.graphics.Color.RGBToHSV(((v shr 16) and 0xFF).toInt(), ((v shr 8) and 0xFF).toInt(), (v and 0xFF).toInt(), hsv)
    return hsv[0]
}

@Composable
private fun Sensors(d: Device) {
    Section(if (d.kind == "appliance") "Estado" else "Medidas") {
        d.sensors.forEachIndexed { i, s ->
            if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(iconFor(s.icon), null, tint = if (s.key.startsWith("ENERGY")) EnergyOrange else SensorGray, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(12.dp))
                Text(s.name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                Text(formatSensor(s.value, s.unit), fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium)
            }
        }
        // Propriedades LG só de leitura (estado, porta, filtro…)
        d.properties.filter { !it.writable }.forEachIndexed { i, p ->
            if (i > 0 || d.sensors.isNotEmpty()) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(p.name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                Text(p.text.ifBlank { "—" }, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HistoryCard(app: MyHomeApp, d: Device) {
    var keys by remember(d.id) { mutableStateOf<List<HistoryKey>?>(null) }
    var key by rememberSaveable(d.id) { mutableStateOf<String?>(null) }
    var hours by rememberSaveable(d.id) { mutableStateOf(24) }
    var data by remember(d.id) { mutableStateOf<History?>(null) }
    var loadedAt by remember { mutableStateOf(0L) }
    var expanded by remember { mutableStateOf(false) }

    LaunchedEffect(d.id) {
        app.repo.call { it.historyKeys(d.id) }.onSuccess { k ->
            keys = k
            if (key == null || k.none { it.key == key }) key = k.firstOrNull()?.key
        }.onFailure { keys = emptyList() }
    }
    LaunchedEffect(key, hours) {
        val k = key ?: return@LaunchedEffect
        app.repo.call { it.history(d.id, k, hours) }.onSuccess { data = it; loadedAt = System.currentTimeMillis() }
    }
    val list = keys ?: return
    if (list.isEmpty()) return

    Section("Histórico") {
        ExposedDropdownMenuBox(expanded, { expanded = it }) {
            OutlinedTextField(
                list.firstOrNull { it.key == key }?.name ?: "", {}, readOnly = true, singleLine = true,
                trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded) },
                modifier = Modifier.fillMaxWidth().menuAnchor(MenuAnchorType.PrimaryNotEditable),
            )
            androidx.compose.material3.DropdownMenu(expanded, { expanded = false }) {
                for (k in list) DropdownMenuItem(text = { Text(k.name) }, onClick = { key = k.key; expanded = false })
            }
        }
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(6 to "6 h", 24 to "24 h", 168 to "7 dias", 720 to "30 dias").forEach { (h, label) ->
                FilterChip(hours == h, onClick = { hours = h }, label = { Text(label) })
            }
        }
        val h = data
        if (h == null || h.key != key) {
            Box(Modifier.fillMaxWidth().height(200.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        } else {
            val pts = h.points.mapNotNull { (at, v) -> parseInstant(at)?.toEpochMilli()?.let { it to v } }
            val until = if (loadedAt > 0) loadedAt else System.currentTimeMillis()
            LineChart(pts, h.step, h.unit, since = until - hours * 3_600_000L, until = until,
                color = if (h.key.startsWith("ENERGY")) EnergyOrange else MaterialTheme.colorScheme.primary,
                modifier = Modifier.fillMaxWidth().height(220.dp))
        }
    }
}

@Composable
private fun Info(d: Device) {
    val rows = listOfNotNull(
        "Tipo" to d.typeName, "Modelo" to d.model, "Firmware" to d.firmware, if (d.kind == "appliance") null else "Tópico" to d.topic, "IP" to d.ip, "MAC" to d.mac,
        "Nome de rede" to d.hostname,
        d.wifi?.let { w -> "Wi-Fi" to listOfNotNull(w.ssid.ifBlank { null }, w.signal?.let { "$it dBm" }, w.rssi?.let { "$it%" }).joinToString(" · ") },
        "Ligado há" to formatUptime(d.uptime),
        "Visto em" to formatDateTime(d.lastSeen),
    ).filter { it.second.isNotBlank() }
    Section("Informações") {
        for ((k, v) in rows) {
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(k, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.width(120.dp))
                Text(v, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun RecentLog(app: MyHomeApp, d: Device) {
    var list by remember(d.id) { mutableStateOf<List<LogEntry>?>(null) }
    LaunchedEffect(d.id) {
        app.repo.call { it.logbook(15, deviceId = d.id) }.onSuccess { list = it }
        app.repo.log.collect { e -> if (e.deviceId == d.id) list = (listOf(e) + (list ?: emptyList())).take(15) }
    }
    val entries = list ?: return
    Section("Diário") {
        if (entries.isEmpty()) Text("Nada ainda", color = MaterialTheme.colorScheme.onSurfaceVariant)
        entries.forEachIndexed { i, e ->
            if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
                Text(formatDateTime(e.at).substringAfter(' ').let { t -> if (formatDay(e.at) == formatDay(java.time.OffsetDateTime.now().toString())) t else formatDateTime(e.at) },
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.width(110.dp).padding(top = 2.dp))
                Text(e.text, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            }
        }
    }
}
