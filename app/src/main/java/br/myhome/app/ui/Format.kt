package br.myhome.app.ui

import java.text.NumberFormat
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

val PT_BR: Locale = Locale.forLanguageTag("pt-BR")

/** Número no formato brasileiro, com casas decimais conforme o tamanho (ou [digits]). */
fun nf(v: Double?, digits: Int? = null): String {
    if (v == null || v.isNaN()) return "—"
    val d = digits ?: when {
        kotlin.math.abs(v) >= 100 -> 0
        kotlin.math.abs(v) >= 10 -> 1
        else -> 2
    }
    val f = NumberFormat.getNumberInstance(PT_BR)
    f.maximumFractionDigits = d
    f.minimumFractionDigits = 0
    return f.format(v)
}

/** "22,7 °C" -> "22,7°C" e "45 W" (unidades de grau e % ficam junto do número). */
fun formatSensor(value: Double, unit: String): String = when {
    unit.isEmpty() -> nf(value)
    unit == "%" || unit.startsWith("°") -> nf(value) + unit
    else -> nf(value) + " " + unit
}

fun parseInstant(iso: String?): Instant? = iso?.let { runCatching { OffsetDateTime.parse(it).toInstant() }.getOrNull() }

private val DATE_TIME = DateTimeFormatter.ofPattern("dd/MM/yyyy HH:mm", PT_BR)
private val TIME = DateTimeFormatter.ofPattern("HH:mm", PT_BR)
private val DAY = DateTimeFormatter.ofPattern("EEEE, dd/MM/yyyy", PT_BR)

fun formatDateTime(iso: String?, zone: ZoneId = ZoneId.systemDefault()): String =
    parseInstant(iso)?.atZone(zone)?.format(DATE_TIME) ?: "—"

fun formatTime(iso: String?, zone: ZoneId = ZoneId.systemDefault()): String =
    parseInstant(iso)?.atZone(zone)?.format(TIME) ?: "—"

fun formatDay(iso: String?, zone: ZoneId = ZoneId.systemDefault()): String =
    parseInstant(iso)?.atZone(zone)?.format(DAY)?.replaceFirstChar { it.uppercase(PT_BR) } ?: "—"

/** "agora", "há 5 min", "há 3 h", "há 2 d". */
fun ago(iso: String?, now: Instant = Instant.now()): String {
    val t = parseInstant(iso) ?: return "nunca"
    val s = Duration.between(t, now).seconds.coerceAtLeast(0)
    return when {
        s < 60 -> "agora"
        s < 3600 -> "há ${s / 60} min"
        s < 86400 -> "há ${s / 3600} h"
        else -> "há ${s / 86400} d"
    }
}

/** Tempo ligado no formato do Tasmota ("2T03:04:05") -> "2 d 03:04:05". */
fun formatUptime(uptime: String): String = if (uptime.isBlank()) "—" else uptime.replace("T", " d ")
