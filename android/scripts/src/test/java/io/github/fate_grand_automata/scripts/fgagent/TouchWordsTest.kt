package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The words over all kinds of pictures. Real ones, like what Mash gets at the end of Septem, can't be in here. */
class TouchWordsTest {
    private val sample = BattleSamples.asset("Kr/touch_screen.png")
    private val words = TouchWords(sample)

    /** Blue, green and red */
    private enum class Behind(val colors: List<IntArray>) {
        White(listOf(intArrayOf(255, 255, 255))),
        Black(listOf(intArrayOf(0, 0, 0))),

        /** Two halves, as where the edge of a figure goes through the words */
        Skin(listOf(intArrayOf(90, 190, 60), intArrayOf(245, 250, 255))),
        Figure(listOf(intArrayOf(250, 245, 240), intArrayOf(30, 25, 30))),
    }

    @TestFactory
    fun `the words are found over any picture`() = SIZES.flatMap { (width, height) ->
        Behind.entries.map { behind ->
            dynamicTest("$behind $width x $height") {
                val seen = words.score(screen(width, height, behind, hasWords = true))
                assertTrue(words.areOn(screen(width, height, behind, hasWords = true)), "$seen")
                assertFalse(words.areOn(screen(width, height, behind, hasWords = false)))
            }
        }
    }

    /** They are higher on the screen for a Holy Grail and the like. */
    @TestFactory
    fun `the words are found at each height`() = SIZES.flatMap { (width, height) ->
        listOf(615, 632, 657).map { top ->
            dynamicTest("$top $width x $height") {
                assertTrue(words.areOn(screen(width, height, Behind.Black, hasWords = true, top)))
            }
        }
    }

    /** In a battle, the covered parts of pictures like that had the shape of the words, but hardly any light. */
    @Test
    fun `a shadow of the words is none`() {
        val faint = Pixels(
            1280,
            720,
            ByteArray(1280 * 720 * 3) { at ->
                val (x, y) = at / 3 % 1280 to at / 3 / 1280

                (20 + 4 * ink(x - 591, y - 657)).roundToInt().toByte()
            },
        )

        assertFalse(words.areOn(faint))
    }

    private fun screen(width: Int, height: Int, behind: Behind, hasWords: Boolean, wordsAt: Int = 657): Pixels {
        val random = Random(1)
        val scale = height / 720.0
        val left = width / 2 - 49 * scale
        val top = wordsAt * scale
        val data = ByteArray(width * height * 3)
        for (y in 0 until height) {
            for (x in 0 until width) {
                val color = behind.colors[if (x < width / 2 + 40 * scale) 0 else behind.colors.lastIndex]
                val (u, v) = ((x - left) / scale).roundToInt() to ((y - top) / scale).roundToInt()
                val ink = if (hasWords) ink(u, v) else 0.0
                val light = if (hasWords) light(u, v) else 0.0
                for (c in 0..2) {
                    val lit = color[c] * (1 - light) + LIGHT[c] * light
                    val value = lit * (1 - ink) + 255 * ink + random.nextInt(-6, 7)
                    data[(y * width + x) * 3 + c] = value.roundToInt().coerceIn(0, 255).toByte()
                }
            }
        }

        return Pixels(width, height, data)
    }

    /** As strong as on the real screen, where it fades out within six pixels */
    private fun light(x: Int, y: Int): Double {
        if (x !in -6..sample.width + 6 || y !in -6..sample.height + 6) return 0.0

        return (-6..6).maxOf { i ->
            (-6..6).maxOf { j -> ink(x + i, y + j) * (.6 - .1 * hypot(i.toDouble(), j.toDouble())) }
        }
    }

    private fun ink(x: Int, y: Int) = if (x in 0 until sample.width &&
        y in 0 until sample.height
    ) {
        ((sample[x, y] - 60) / 160.0).coerceIn(0.0, 1.0)
    } else {
        0.0
    }

    private companion object {
        val SIZES = listOf(1280 to 720, 1920 to 1080, 2340 to 1080)
        val LIGHT = intArrayOf(255, 190, 90)
    }
}
