package br.myhome.app.ui

import android.os.Build
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import br.myhome.app.AppSettings
import br.myhome.app.MyHomeApp
import br.myhome.app.api.ApiException
import br.myhome.app.api.MyHomeClient
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Entrada: endereço do servidor, usuário e senha. O servidor devolve uma chave só deste aparelho. */
@Composable
fun LoginScreen(app: MyHomeApp, onLoggedIn: () -> Unit) {
    val settings = app.settings
    var url by remember { mutableStateOf(settings.serverUrl.ifBlank { AppSettings.DEFAULT_URL }) }
    var user by remember { mutableStateOf(settings.username) }
    var password by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    val submit: () -> Unit = submit@{
        if (busy || url.isBlank() || user.isBlank() || password.isEmpty()) return@submit
        busy = true
        error = null
        scope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching { MyHomeClient.login(url, user.trim(), password, "${Build.MANUFACTURER} ${Build.MODEL}".trim()) }
            }
            busy = false
            result.onSuccess { (key, u) ->
                settings.serverUrl = MyHomeClient.normalize(url)
                settings.apiKey = key
                settings.username = u.username
                settings.displayName = u.name
                settings.isAdmin = u.isAdmin
                onLoggedIn()
            }.onFailure { e ->
                error = when {
                    e is ApiException && e.code == 401 -> "Usuário ou senha inválidos."
                    e is ApiException -> "O servidor respondeu: ${e.message}"
                    else -> "Não foi possível falar com o servidor (${e.javaClass.simpleName}). Confira o endereço e a rede."
                }
            }
        }
    }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            BrandTitle(size = 36)
            Spacer(Modifier.height(4.dp))
            Text("Seus aparelhos Tasmota", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
            AppCard(Modifier.widthIn(max = 420.dp).fillMaxWidth()) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    OutlinedTextField(
                        url, { url = it }, label = { Text("Servidor") }, singleLine = true,
                        supportingText = { Text("Ex.: ${AppSettings.DEFAULT_URL}") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        user, { user = it }, label = { Text("Usuário") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next), modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        password, { password = it }, label = { Text("Senha") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = { submit() }),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium) }
                    Button(onClick = submit, enabled = !busy, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        if (busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp) else Text("Entrar")
                    }
                }
            }
        }
    }
}
