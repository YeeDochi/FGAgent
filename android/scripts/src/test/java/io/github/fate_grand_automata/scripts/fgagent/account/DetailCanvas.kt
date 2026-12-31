package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.lib_automata.Pixels
import kotlin.math.roundToInt

/** To draw the details of a servant from the samples of the app, because a real screen shows somebody's account */
internal class DetailCanvas(private val width: Int = 1920, private val height: Int = 1080) {
    val data = ByteArray(width * height * 3) { 45 }

    fun put(picture: Pixels, left: Double, top: Double) {
        for (y in 0 until picture.height) {
            for (x in 0 until picture.width) {
                val i = ((top.roundToInt() + y) * width + left.roundToInt() + x) * 3
                data.fill(picture[x, y, 0].toByte(), i, i + 3)
            }
        }
    }

    /** @param color blue, green and red */
    fun fill(xs: IntRange, ys: IntRange, vararg color: Int) {
        for (y in ys) for (x in xs) for (c in 0..2) data[(y * width + x) * 3 + c] = color[c].toByte()
    }

    val picture get() = MenuPicture(Pixels(width, height, data))

    fun number(text: String, x: Double, y: Double = 530.4) {
        var middle = x
        for (char in text) {
            if (char == ',') {
                middle += 6.6
                continue
            }
            val glyph = digits.getValue(if (char == '/') "slash" else "$char")
            put(glyph, middle - (glyph.width - 1) / 2.0, y - (glyph.height - 1) / 2.0)
            middle += 21.15
        }
    }

    /** White letters on black as on the screen, in any colour */
    fun word(picture: Pixels, left: Int, top: Int, light: Double = 1.0, color: List<Double> = listOf(1.0, 1.0, 1.0)) {
        for (y in 0 until picture.height) {
            for (x in 0 until picture.width) {
                val value = 45 + (picture[x, y, 0] - 45) * light
                fill(
                    left + x..left + x,
                    top + y..top + y,
                    *color.map {
                        (value * it).toInt().coerceIn(0, 255)
                    }.toIntArray(),
                )
            }
        }
    }

    /** @param level `null` for a class skill, 0 for one that is locked */
    fun skill(number: Int, y: Int, level: Int?, isOwn: Boolean, end: Int = 600) {
        val color = if (isOwn) listOf(1.0, 0.85, 0.67) else listOf(0.74, 0.97, 0.67)
        word(label, 790, y, color = color)
        word(digits.getValue("skill_$number"), 874, y, color = color)
        // The name itself, in place of its letters
        val light = if (level == 0) 0.4 else 1.0
        word(label, 1130, y, light)
        if (level == null || level == 0) return
        word(digits.getValue("level"), 790 + end, y)
        "$level".forEachIndexed { i, digit -> word(digits.getValue("level_$digit"), 790 + end + 54 + 23 * i, y) }
    }

    /** The end of a name that would be too long: the game makes it narrower, to [share] of its width. */
    fun narrowLevel(level: Int, y: Int, share: Double) {
        val text = DetailCanvas(54 + 23 * "$level".length, 38)
        text.word(digits.getValue("level"), 0, 0)
        "$level".forEachIndexed { i, digit -> text.word(digits.getValue("level_$digit"), 54 + 23 * i, 0) }
        val gray = GrayImage.of(text.picture.screen)
        val narrow = gray.resizeCubic((gray.width * share).roundToInt(), gray.height)
        val values = ByteArray(narrow.values.size) { narrow.values[it].toInt().toByte() }
        put(Pixels(narrow.width, narrow.height, values), 790.0 + 1030 - narrow.width, y.toDouble())
    }

    /** In colour, where black is transparent. The codes hang over the upper right corners of the cards. */
    fun code(icon: Pixels, x: Int, y: Int) {
        for (dy in 0 until icon.height) {
            for (dx in 0 until icon.width) {
                val color = (0..2).map { icon[dx, dy, it] }
                val left = x - icon.width / 2 + dx
                if (color.any { it > 0 }) fill(left..left, y - 28 + dy..y - 28 + dy, *color.toIntArray())
            }
        }
    }

    companion object {
        val digits = AccountSamples.pictures("detail_digits")
        val label = BattleSamples.asset("Kr/account/detail_skill.png")
        private val finder = MenuFinder(AccountSamples.pictures("account"))
        val reader = DetailReader(finder, label, digits)
        val codes by lazy { CodeReader(finder, AccountSamples.codes) }
    }
}
