package br.myhome.app

import br.myhome.app.api.ApiException
import br.myhome.app.api.MyHomeClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * Conversa com um servidor MyHome de verdade. Só roda com MYHOME_IT_URL, MYHOME_IT_USER e MYHOME_IT_PASSWORD
 * definidos (por exemplo, um servidor de teste local); sem eles, é ignorado.
 */
class ServerIntegrationTest {
    private val url = System.getenv("MYHOME_IT_URL").orEmpty()

    @Test fun talksToServer() {
        assumeTrue(url.isNotEmpty())
        val (key, user) = MyHomeClient.login(url, System.getenv("MYHOME_IT_USER")!!, System.getenv("MYHOME_IT_PASSWORD")!!, "teste")
        assertTrue(key.startsWith("mhk_"))
        val c = MyHomeClient(url, key)
        assertEquals(user.username, c.me().username)

        val (devices, _, mqtt) = c.devices()
        assertTrue(mqtt)
        assertTrue(devices.isNotEmpty())
        val d = devices.first { it.relays.isNotEmpty() }
        val before = d.relays[0].state
        c.power(d.id, 1, "TOGGLE")
        Thread.sleep(800)
        assertTrue(c.device(d.id).relays[0].state != before)

        assertTrue(c.historyKeys(d.id).isNotEmpty())
        c.energy(7)
        assertTrue(c.logbook(10).isNotEmpty())
        c.schedules()

        // Eventos ao vivo: o primeiro é "hello"
        val types = mutableListOf<String>()
        c.events(onOpen = {}, onEvent = { t, _ -> types += t }, isActive = { types.isEmpty() })
        assertEquals("hello", types.first())

        c.logout()
        try { c.me(); throw AssertionError("a chave deveria ter sido revogada") } catch (e: ApiException) { assertEquals(401, e.code) }
    }
}
