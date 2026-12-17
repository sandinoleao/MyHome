package br.myhome.app

import android.graphics.Bitmap
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.activity.ComponentActivity
import android.graphics.Canvas
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.performClick
import br.myhome.app.api.MyHomeClient
import br.myhome.app.ui.LoginScreen
import br.myhome.app.ui.MainScreen
import br.myhome.app.ui.MyHomeTheme
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.io.FileOutputStream

/**
 * Renderiza as telas com dados de um servidor de teste e grava PNGs em app/build/screenshots.
 * Só roda com MYHOME_IT_URL, MYHOME_IT_USER e MYHOME_IT_PASSWORD definidos (veja docs/ANDROID.md).
 */
@OptIn(ExperimentalTestApi::class)
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w400dp-h860dp-xhdpi")
class ScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()
    private val url = System.getenv("MYHOME_IT_URL").orEmpty()
    private val out = File("build/screenshots").apply { mkdirs() }

    private fun shot(name: String) {
        rule.waitForIdle()
        val view = rule.activity.window.decorView
        val bmp = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        rule.runOnUiThread { view.draw(Canvas(bmp)) }
        FileOutputStream(File(out, "$name.png")).use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun waitText(text: String) = rule.waitUntil(15_000) {
        rule.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().isNotEmpty()
    }

    @Test fun login() {
        assumeTrue(url.isNotEmpty())
        val app = rule.activity.application as MyHomeApp
        rule.setContent { MyHomeTheme { LoginScreen(app) {} } }
        shot("login")
    }

    @Test fun screens() {
        assumeTrue(url.isNotEmpty())
        val app = rule.activity.application as MyHomeApp
        val (key, user) = MyHomeClient.login(url, System.getenv("MYHOME_IT_USER")!!, System.getenv("MYHOME_IT_PASSWORD")!!, "teste")
        app.settings.serverUrl = url
        app.settings.apiKey = key
        app.settings.username = user.username
        app.settings.isAdmin = user.isAdmin
        rule.setContent { MyHomeTheme { MainScreen(app) {} } }
        waitText("Luz da sala")
        shot("overview")
        for ((tab, wait, name) in listOf(
            Triple("Aparelhos", "Sonoff", "devices"),
            Triple("Energia", "kWh", "energy"),
            Triple("Diário", ":", "logbook"),
            Triple("Agenda", "agendamento", "schedules"),
        )) {
            rule.onAllNodesWithText(tab).onFirst().performClick()
            runCatching { waitText(wait) }
            Thread.sleep(500)
            shot(name)
        }
        rule.onAllNodesWithText("Aparelhos").onFirst().performClick()
        waitText("Luz da sala")
        rule.onAllNodesWithText("Luz da sala").onFirst().performClick()
        runCatching { waitText("Histórico") }
        Thread.sleep(1000)
        shot("device")
    }
}
