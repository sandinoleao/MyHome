package br.myhome.app

import br.myhome.app.ui.ago
import br.myhome.app.ui.formatDateTime
import br.myhome.app.ui.formatSensor
import br.myhome.app.ui.formatUptime
import br.myhome.app.ui.nf
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class FormatTest {
    @Test fun numbers() {
        assertEquals("1.234", nf(1234.4))
        assertEquals("22,7", nf(22.74))
        assertEquals("0,31", nf(0.31))
        assertEquals("—", nf(null))
        assertEquals("45%", formatSensor(45.0, "%"))
        assertEquals("230 V", formatSensor(230.0, "V"))
    }

    @Test fun dates() {
        val sp = ZoneId.of("America/Sao_Paulo")
        assertEquals("17/12/2026 09:00", formatDateTime("2026-12-17T12:00:00+00:00", sp))
        assertEquals("—", formatDateTime(null, sp))
        val now = Instant.parse("2026-12-17T12:00:00Z")
        assertEquals("há 5 min", ago("2026-12-17T11:55:00+00:00", now))
        assertEquals("nunca", ago(null, now))
        assertEquals("1 d 02:03:04", formatUptime("1T02:03:04"))
    }
}
