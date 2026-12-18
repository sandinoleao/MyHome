package br.myhome.app.ui

import br.myhome.app.api.Device

/** Um cartão da Visão geral (como as "entidades" do Home Assistant): um relé, uma persiana ou um sensor. */
data class Entity(
    val id: String,
    val device: Device,
    /** light, switch, shutter, sensor, energy ou appliance */
    val kind: String,
    val icon: String,
    val name: String,
    val state: String,
    val on: Boolean = false,
    val relay: Int? = null,
    val shutter: Int? = null,
    val sensorKey: String? = null,
)

private val MAIN_SENSORS = setOf("Temperature", "Humidity", "Illuminance", "Pressure", "CarbonDioxide", "PM2.5", "Distance")

/** Cartões de um aparelho, na mesma regra da página do servidor. */
fun entities(dev: Device): List<Entity> {
    val out = mutableListOf<Entity>()
    if (dev.kind == "appliance") {
        // Aparelho de nuvem (LG, SmartThings): um cartão só, com o resumo do servidor; toque liga/desliga quando ele aceita.
        val r = dev.relays.firstOrNull()
        val state = if (dev.online) dev.status.ifBlank { "—" } else "Offline"
        val kind = if (r?.type == "light") "light" else "appliance"
        return listOf(Entity("${dev.id}-lg", dev, kind, dev.icon.ifBlank { "appliance" }, dev.name, state,
            on = r?.on == true, relay = r?.index))
    }
    for (r in dev.relays) {
        val light = dev.relayIsLight(r)
        var state = when (r.state) { "ON" -> "Ligado"; "OFF" -> "Desligado"; else -> "—" }
        if (light) {
            state = when (r.state) { "ON" -> "Acesa"; "OFF" -> "Apagada"; else -> "—" }
            val l = dev.light
            if (r.on && l != null && l.dimmer != null && "dimmer" in l.caps) state += " · ${l.dimmer}%"
        }
        out += Entity("${dev.id}-r${r.index}", dev, if (light) "light" else "switch", if (light) "lightbulb" else "plug",
            r.name, state, on = r.on, relay = r.index)
    }
    for ((idx, pos) in dev.shutters) {
        val state = when {
            pos == null -> "—"
            pos >= 100 -> "Aberta"
            pos <= 0 -> "Fechada"
            else -> "$pos% aberta"
        }
        out += Entity("${dev.id}-s$idx", dev, "shutter", "shutter",
            if (dev.shutters.size > 1) "${dev.name} $idx" else dev.name, state, shutter = idx)
    }
    var sensors = dev.sensors.filter { it.key.substringAfterLast('.') in MAIN_SENSORS }
    val power = dev.sensors.firstOrNull { it.key == "ENERGY.Power" }
    if (sensors.isEmpty() && power == null && dev.relays.isEmpty() && dev.sensors.isNotEmpty()) sensors = listOf(dev.sensors.first())
    // Com mais de um cartão no aparelho, o nome é a medida e o aparelho vai junto do valor.
    val many = dev.relays.isNotEmpty() || sensors.size + (if (power != null) 1 else 0) > 1
    for (s in sensors + listOfNotNull(power)) {
        val value = formatSensor(s.value, s.unit)
        out += Entity("${dev.id}-${s.key}", dev, if (s === power) "energy" else "sensor", s.icon, if (many) s.name else dev.name,
            if (many) "$value · ${dev.name}" else value, sensorKey = s.key)
    }
    if (out.isEmpty()) out += Entity("${dev.id}-dev", dev, "sensor", "devices", dev.name, if (dev.online) "Online" else "Offline")
    return out
}
