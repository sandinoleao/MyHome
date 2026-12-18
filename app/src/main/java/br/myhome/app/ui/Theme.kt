package br.myhome.app.ui

import android.os.Build
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AcUnit
import androidx.compose.material.icons.filled.Air
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.Checkroom
import androidx.compose.material.icons.filled.CleaningServices
import androidx.compose.material.icons.filled.Countertops
import androidx.compose.material.icons.filled.Dry
import androidx.compose.material.icons.filled.Kitchen
import androidx.compose.material.icons.filled.LocalLaundryService
import androidx.compose.material.icons.filled.Microwave
import androidx.compose.material.icons.filled.Timer
import androidx.compose.material.icons.filled.Toys
import androidx.compose.material.icons.filled.Battery5Bar
import androidx.compose.material.icons.filled.DirectionsRun
import androidx.compose.material.icons.filled.DoorFront
import androidx.compose.material.icons.filled.Garage
import androidx.compose.material.icons.filled.Hub
import androidx.compose.material.icons.filled.LocalFireDepartment
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Speaker
import androidx.compose.material.icons.filled.Tv
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.filled.Whatshot
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Power
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.Thermostat
import androidx.compose.material.icons.filled.ViewDay
import androidx.compose.material.icons.filled.WaterDrop
import androidx.compose.material.icons.filled.WbSunny
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import br.myhome.app.R

/** Poppins (SIL Open Font License 1.1, ver assets/licenses/poppins-OFL.txt), a mesma do MyHealth. */
val Poppins = FontFamily(
    Font(R.font.poppins_light, FontWeight.Light),
    Font(R.font.poppins_semibold, FontWeight.SemiBold),
)

val BrandBlue = Color(0xFF2F80ED)
val BrandCyan = Color(0xFF5FD3F5)
val BrandNavy = Color(0xFF1F3A5F)
val OkGreen = Color(0xFF2E9D57)
val WarnAmber = Color(0xFFE5A50A)
val DangerRed = Color(0xFFC0392B)

// Cores dos cartões (as mesmas da página do servidor)
val LightOn = Color(0xFFF5A623)
val SwitchOn = BrandBlue
val SensorGray = Color(0xFF5B7083)
val EnergyOrange = Color(0xFFEF8A17)
val ShutterPurple = Color(0xFF7B61FF)
val ApplianceTeal = Color(0xFF00897B)

@Composable
fun MyHomeTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val ctx = LocalContext.current
    val scheme = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> if (dark) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
        dark -> darkColorScheme(primary = Color(0xFF9CC3F5))
        else -> lightColorScheme(primary = BrandNavy)
    }
    MaterialTheme(colorScheme = scheme, content = content)
}

/** Cartão padrão: claro com contorno fino (como no MyHealth e na página do MyHome). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppCard(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val dark = isSystemInDarkTheme()
    val colors = CardDefaults.cardColors(
        containerColor = if (dark) MaterialTheme.colorScheme.surfaceContainer else MaterialTheme.colorScheme.surfaceContainerLowest,
    )
    val border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = if (dark) 0.4f else 0.7f))
    if (onClick != null) Card(onClick = onClick, modifier = modifier, colors = colors, border = border, content = content)
    else Card(modifier = modifier, colors = colors, border = border, content = content)
}

/** Nome do app: "My" fino, "Home" forte em azul. */
@Composable
fun BrandTitle(size: Int = 24) {
    val base = if (isSystemInDarkTheme()) Color(0xFFE3E8EF) else BrandNavy
    val accent = if (isSystemInDarkTheme()) BrandCyan else BrandBlue
    Text(
        buildAnnotatedString {
            withStyle(SpanStyle(fontWeight = FontWeight.Light, color = base)) { append("My") }
            withStyle(SpanStyle(fontWeight = FontWeight.SemiBold, color = accent)) { append("Home") }
        },
        fontFamily = Poppins,
        fontSize = size.sp,
        letterSpacing = (-0.3).sp,
    )
}

/** Ícone pelo nome usado na API ("lightbulb", "thermometer"...). */
fun iconFor(name: String): ImageVector = when (name) {
    "lightbulb" -> Icons.Filled.Lightbulb
    "plug" -> Icons.Filled.Power
    "shutter" -> Icons.Filled.ViewDay
    "thermometer" -> Icons.Filled.Thermostat
    "water" -> Icons.Filled.WaterDrop
    "flash" -> Icons.Filled.Bolt
    "brightness" -> Icons.Filled.WbSunny
    "devices", "appliance" -> Icons.Filled.Devices
    "washer" -> Icons.Filled.LocalLaundryService
    "dryer", "tumble-dryer" -> Icons.Filled.Dry
    "fridge" -> Icons.Filled.Kitchen
    "air-conditioner" -> Icons.Filled.AcUnit
    "air-purifier", "humidifier" -> Icons.Filled.Air
    "fan", "ceiling-fan" -> Icons.Filled.Toys
    "dishwasher", "stove" -> Icons.Filled.Countertops
    "microwave" -> Icons.Filled.Microwave
    "robot-vacuum" -> Icons.Filled.CleaningServices
    "water-boiler" -> Icons.Filled.Whatshot
    "hanger" -> Icons.Filled.Checkroom
    "timer" -> Icons.Filled.Timer
    "television" -> Icons.Filled.Tv
    "lock" -> Icons.Filled.Lock
    "door" -> Icons.Filled.DoorFront
    "motion" -> Icons.Filled.DirectionsRun
    "smoke" -> Icons.Filled.LocalFireDepartment
    "speaker" -> Icons.Filled.Speaker
    "garage" -> Icons.Filled.Garage
    "valve" -> Icons.Filled.WaterDrop
    "cctv" -> Icons.Filled.Videocam
    "battery" -> Icons.Filled.Battery5Bar
    "account" -> Icons.Filled.Person
    "smartthings" -> Icons.Filled.Hub
    else -> Icons.Filled.Speed
}

/** Cor do cartão conforme o tipo e o estado. */
fun entityColor(kind: String, on: Boolean, online: Boolean, muted: Color): Color = when {
    !online -> muted
    kind == "light" && on -> LightOn
    kind == "switch" && on -> SwitchOn
    kind == "appliance" && on -> ApplianceTeal
    kind == "energy" -> EnergyOrange
    kind == "shutter" -> ShutterPurple
    kind == "sensor" -> SensorGray
    else -> muted
}
