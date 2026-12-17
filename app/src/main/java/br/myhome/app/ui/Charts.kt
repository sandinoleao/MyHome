package br.myhome.app.ui

import android.graphics.Paint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val HOUR = DateTimeFormatter.ofPattern("HH:mm")
private val DAY_MONTH = DateTimeFormatter.ofPattern("dd/MM")

/**
 * Linha no tempo (como o histórico da página). [points]: (instante em ms, valor).
 * [step]: degraus de liga/desliga (1/0), estendidos até agora.
 */
@Composable
fun LineChart(
    points: List<Pair<Long, Double>>,
    step: Boolean,
    unit: String,
    since: Long,
    until: Long = System.currentTimeMillis(),
    color: Color = MaterialTheme.colorScheme.primary,
    modifier: Modifier = Modifier,
) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val grid = MaterialTheme.colorScheme.outlineVariant
    val density = LocalDensity.current
    var selected by remember(points) { mutableStateOf<Int?>(null) }
    val fmt = { v: Double -> if (step) (if (v >= 0.5) "Ligado" else "Desligado") else formatSensor(v, unit) }
    val zone = ZoneId.systemDefault()

    Column(modifier) {
        if (points.isEmpty()) {
            Text("Sem dados no período", color = muted, style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.height(200.dp))
            return@Column
        }
        val pts = if (step) points + (until to points.last().second) else points
        val x0 = since.toDouble()
        val x1 = maxOf(until, pts.last().first).toDouble()
        var y0 = if (step) -0.1 else pts.minOf { it.second }
        var y1 = if (step) 1.1 else pts.maxOf { it.second }
        if (y0 == y1) { y0 -= 1; y1 += 1 }
        if (!step) { val pad = (y1 - y0) * 0.08; y0 -= pad; y1 += pad }
        val left = with(density) { (if (step) 64.dp else 44.dp).toPx() }
        val bottom = with(density) { 22.dp.toPx() }
        val top = with(density) { 8.dp.toPx() }
        val textPx = with(density) { 11.dp.toPx() }

        fun pick(x: Float, width: Float) {
            val t = x0 + (x - left) / (width - left) * (x1 - x0)
            selected = if (step) points.indexOfLast { it.first <= t }.takeIf { it >= 0 }
            else points.indices.minByOrNull { kotlin.math.abs(points[it].first - t) }
        }

        Canvas(
            Modifier.fillMaxWidth().height(200.dp)
                .pointerInput(points) { detectTapGestures { pick(it.x, size.width.toFloat()) } }
                .pointerInput(points) {
                    detectDragGestures(onDragEnd = {}) { change, _ -> pick(change.position.x, size.width.toFloat()) }
                },
        ) {
            val w = size.width
            val h = size.height
            val X = { t: Double -> (left + (t - x0) / (x1 - x0).coerceAtLeast(1.0) * (w - left)).toFloat() }
            val Y = { v: Double -> (top + (1 - (v - y0) / (y1 - y0)) * (h - top - bottom)).toFloat() }
            val paint = Paint().apply { this.color = muted.toArgb(); textSize = textPx; isAntiAlias = true }
            val ticks = if (step) listOf(0.0, 1.0) else (0..4).map { y0 + (y1 - y0) * it / 4 }
            for (v in ticks) {
                drawLine(grid, Offset(left, Y(v)), Offset(w, Y(v)), strokeWidth = 1f)
                paint.textAlign = Paint.Align.RIGHT
                val label = if (step) (if (v > 0.5) "Ligado" else "Desligado") else nf(v)
                drawContext.canvas.nativeCanvas.drawText(label, left - 6f, Y(v) + textPx / 3, paint)
            }
            val span = x1 - x0
            for (i in 0..3) {
                val t = x0 + span * i / 3
                val z = Instant.ofEpochMilli(t.toLong()).atZone(zone)
                val label = if (span <= 2 * 86_400_000.0) z.format(HOUR) else z.format(DAY_MONTH)
                paint.textAlign = when (i) { 0 -> Paint.Align.LEFT; 3 -> Paint.Align.RIGHT; else -> Paint.Align.CENTER }
                drawContext.canvas.nativeCanvas.drawText(label, X(t), h - 4f, paint)
            }
            val path = Path()
            pts.forEachIndexed { i, (t, v) ->
                val x = X(t.toDouble())
                val y = Y(v)
                if (i == 0) path.moveTo(x, y)
                else if (step) { path.lineTo(x, Y(pts[i - 1].second)); path.lineTo(x, y) }
                else path.lineTo(x, y)
            }
            if (step) {
                val area = Path().apply {
                    addPath(path)
                    lineTo(X(pts.last().first.toDouble()), Y(0.0))
                    lineTo(X(pts.first().first.toDouble()), Y(0.0))
                    close()
                }
                drawPath(area, color.copy(alpha = 0.15f))
            }
            drawPath(path, color, style = Stroke(width = 2.dp.toPx()))
            selected?.let { i ->
                val (t, v) = points[i]
                val x = X(t.toDouble())
                drawLine(muted, Offset(x, top), Offset(x, h - bottom), strokeWidth = 1f,
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)))
                drawCircle(color, 4.dp.toPx(), Offset(x, Y(v)))
            }
        }
        val i = selected
        val (t, v) = if (i != null) points[i] else points.last()
        Text(
            (if (i == null) "Último: " else "") + "${fmt(v)} em ${Instant.ofEpochMilli(t).atZone(zone).format(DateTimeFormatter.ofPattern("dd/MM/yyyy HH:mm"))}",
            color = muted, style = MaterialTheme.typography.bodySmall,
        )
    }
}

/** Barras por dia (consumo de energia). [labels]: datas "2026-12-01". */
@Composable
fun BarChart(labels: List<String>, values: List<Double>, unit: String, color: Color, modifier: Modifier = Modifier) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val grid = MaterialTheme.colorScheme.outlineVariant
    val density = LocalDensity.current
    var selected by remember(labels, values) { mutableStateOf<Int?>(null) }
    val left = with(density) { 40.dp.toPx() }
    val bottom = with(density) { 22.dp.toPx() }
    val top = with(density) { 8.dp.toPx() }
    val textPx = with(density) { 11.dp.toPx() }
    val dayLabel = { s: String -> s.split("-").let { if (it.size == 3) "${it[2]}/${it[1]}" else s } }

    Column(modifier) {
        Canvas(
            Modifier.fillMaxWidth().height(200.dp).pointerInput(labels, values) {
                detectTapGestures { p ->
                    val bw = (size.width - left) / labels.size.coerceAtLeast(1)
                    selected = ((p.x - left) / bw).toInt().takeIf { it in labels.indices }
                }
            },
        ) {
            val w = size.width
            val h = size.height
            val max = (values.maxOrNull() ?: 0.0).coerceAtLeast(0.001) * 1.1
            val Y = { v: Double -> (top + (1 - v / max) * (h - top - bottom)).toFloat() }
            val paint = Paint().apply { this.color = muted.toArgb(); textSize = textPx; isAntiAlias = true }
            for (i in 0..4) {
                val v = max * i / 4
                drawLine(grid, Offset(left, Y(v)), Offset(w, Y(v)), strokeWidth = 1f)
                paint.textAlign = Paint.Align.RIGHT
                drawContext.canvas.nativeCanvas.drawText(nf(v), left - 6f, Y(v) + textPx / 3, paint)
            }
            val bw = (w - left) / labels.size.coerceAtLeast(1)
            val every = kotlin.math.ceil(labels.size / 6.0).toInt().coerceAtLeast(1)
            labels.forEachIndexed { i, label ->
                val x = left + i * bw
                val v = values.getOrElse(i) { 0.0 }
                val c = if (selected == i) color.copy(alpha = 0.7f) else color
                drawRoundRect(c, Offset(x + bw * 0.15f, Y(v)), Size(bw * 0.7f, (Y(0.0) - Y(v)).coerceAtLeast(0f)),
                    CornerRadius(3.dp.toPx()))
                if (i % every == 0) {
                    paint.textAlign = Paint.Align.CENTER
                    drawContext.canvas.nativeCanvas.drawText(dayLabel(label), x + bw / 2, h - 4f, paint)
                }
            }
        }
        val i = selected
        Text(
            if (i != null) "${dayLabel(labels[i])}: ${nf(values.getOrElse(i) { 0.0 })} $unit" else "Toque numa barra para ver o valor",
            color = muted, style = MaterialTheme.typography.bodySmall,
        )
    }
}
