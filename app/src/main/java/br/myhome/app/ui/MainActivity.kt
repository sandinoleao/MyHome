package br.myhome.app.ui

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ExitToApp
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.OpenInBrowser
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.WifiOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import br.myhome.app.HomeRepository
import br.myhome.app.MyHomeApp

class MainActivity : ComponentActivity() {

    private val app get() = application as MyHomeApp

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            MyHomeTheme {
                AppRoot(app)
            }
        }
    }

    // Eventos ao vivo só com o app na frente (economiza bateria e rede).
    override fun onStart() {
        super.onStart()
        if (app.settings.loggedIn) app.repo.startLive()
    }

    override fun onStop() {
        super.onStop()
        app.repo.stopLive()
    }
}

/** Abas da barra inferior. */
enum class Tab(val label: String, val icon: ImageVector) {
    Overview("Início", Icons.Filled.Dashboard),
    Devices("Aparelhos", Icons.Filled.Devices),
    Energy("Energia", Icons.Filled.Bolt),
    Logbook("Diário", Icons.Filled.History),
    Schedules("Agenda", Icons.Filled.Schedule),
}

@Composable
fun AppRoot(app: MyHomeApp) {
    var loggedIn by remember { mutableStateOf(app.settings.loggedIn) }
    LaunchedEffect(Unit) { app.repo.signedOut.collect { loggedIn = false } }
    if (!loggedIn) {
        LoginScreen(app, onLoggedIn = {
            loggedIn = true
            app.repo.startLive()
        })
    } else {
        MainScreen(app, onSignOut = {
            app.repo.signOut()
            loggedIn = false
        })
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MainScreen(app: MyHomeApp, onSignOut: () -> Unit) {
    var tab by rememberSaveable { mutableStateOf(Tab.Overview) }
    var deviceId by rememberSaveable { mutableStateOf<Int?>(null) }
    BackHandler(enabled = deviceId != null || tab != Tab.Overview) {
        if (deviceId != null) deviceId = null else tab = Tab.Overview
    }
    val open: (Int) -> Unit = { deviceId = it }

    val id = deviceId
    if (id != null) {
        DeviceScreen(app, id, onBack = { deviceId = null })
        return
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { BrandTitle() },
                actions = { StatusChip(app.repo); AccountMenu(app, onSignOut) },
            )
        },
        bottomBar = {
            NavigationBar {
                Tab.entries.forEach { t ->
                    NavigationBarItem(
                        selected = tab == t, onClick = { tab = t },
                        icon = { Icon(t.icon, contentDescription = null) }, label = { Text(t.label) },
                    )
                }
            }
        },
    ) { padding ->
        Box(Modifier.padding(padding)) {
            when (tab) {
                Tab.Overview -> OverviewScreen(app, open)
                Tab.Devices -> DevicesScreen(app, open)
                Tab.Energy -> EnergyScreen(app, open)
                Tab.Logbook -> LogbookScreen(app, open)
                Tab.Schedules -> SchedulesScreen(app, open)
            }
        }
    }
}

/** Aviso na barra superior: sem conexão com o servidor ou servidor sem MQTT. */
@Composable
private fun StatusChip(repo: HomeRepository) {
    val link by repo.link.collectAsState()
    val mqtt by repo.mqtt.collectAsState()
    val error by repo.error.collectAsState()
    val text = when {
        error != null && link != HomeRepository.Link.Live -> "Sem conexão"
        !mqtt -> "MQTT"
        else -> return
    }
    AssistChip(
        onClick = {}, label = { Text(text) },
        leadingIcon = { Icon(Icons.Filled.WifiOff, null, Modifier.size(AssistChipDefaults.IconSize)) },
        colors = AssistChipDefaults.assistChipColors(labelColor = DangerRed, leadingIconContentColor = DangerRed),
    )
}

@Composable
private fun AccountMenu(app: MyHomeApp, onSignOut: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    val ctx = androidx.compose.ui.platform.LocalContext.current
    Box {
        IconButton(onClick = { open = true }) { Icon(Icons.Filled.MoreVert, "Menu") }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(
                text = {
                    Text(app.settings.displayName.ifBlank { app.settings.username } +
                        if (app.settings.isAdmin) " · administrador" else "")
                },
                leadingIcon = { Icon(Icons.Filled.Person, null) }, onClick = {}, enabled = false,
            )
            DropdownMenuItem(
                text = { Text("Abrir no navegador") },
                leadingIcon = { Icon(Icons.Filled.OpenInBrowser, null) },
                onClick = {
                    open = false
                    runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(app.settings.serverUrl))) }
                },
            )
            DropdownMenuItem(
                text = { Text("Sair") },
                leadingIcon = { Icon(Icons.AutoMirrored.Filled.ExitToApp, null) },
                onClick = { open = false; confirm = true },
            )
        }
    }
    if (confirm) {
        AlertDialog(
            onDismissRequest = { confirm = false },
            title = { Text("Sair do MyHome?") },
            text = { Text("A chave deste aparelho será revogada no servidor. Para voltar, entre de novo com usuário e senha.") },
            confirmButton = { TextButton(onClick = { confirm = false; onSignOut() }) { Text("Sair") } },
            dismissButton = { TextButton(onClick = { confirm = false }) { Text("Cancelar") } },
        )
    }
}

/** Espaçamento padrão das listas. */
val ListPadding = PaddingValues(start = 12.dp, end = 12.dp, top = 8.dp, bottom = 16.dp)

@Composable
fun EmptyMessage(title: String, detail: String? = null) {
    Column(Modifier.fillMaxWidth().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(title, style = MaterialTheme.typography.titleMedium)
        if (detail != null) {
            Spacer(Modifier.height(8.dp))
            Text(detail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** Ponto verde (online) ou vermelho (offline). */
@Composable
fun OnlineDot(online: Boolean) {
    Box(Modifier.size(9.dp).background(if (online) OkGreen else DangerRed, CircleShape))
}
