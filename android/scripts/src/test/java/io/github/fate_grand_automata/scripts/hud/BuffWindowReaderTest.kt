package io.github.fate_grand_automata.scripts.hud

import io.github.fate_grand_automata.scripts.hud.BuffWindowReader.Page
import io.github.fate_grand_automata.scripts.hud.BuffWindowReader.Pages
import io.github.fate_grand_automata.scripts.hud.BuffWindowReader.Place
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import kotlin.math.max
import kotlin.math.min
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Windows that are drawn, because a real one shows somebody's battle */
class BuffWindowReaderTest {
    private val reader = BuffSamples.window

    private fun seen(text: String): SeenBuff {
        val parts = text.split(' ')

        return SeenBuff(
            parts[0].takeIf { it != "?" }?.let(BuffSamples::buff),
            parts.find { it.endsWith('T') }?.dropLast(1)?.toInt(),
            parts.find { it.endsWith('x') }?.dropLast(1)?.toInt(),
        )
    }

    /** @param offset how far the list was moved */
    private fun window(place: Place, buffs: List<SeenBuff>, offset: Int = 0, isWide: Boolean = false): Pixels {
        val canvas = BuffSamples.Canvas(isWide, 0..60)
        val shift = (canvas.width - 1280) / 2
        canvas.word("title", 548 + shift, place.rows.first - 45)
        for ((i, buff) in buffs.withIndex()) {
            val y = place.top + i * BuffWindowReader.PITCH - offset
            // The edge of the list cuts off what is beyond
            if (y !in place.rows.first - 90..place.rows.last) continue
            fun isInView(y: Int, height: Int) = y >= place.rows.first && y + height <= place.rows.last
            val names = max(y, place.rows.first)..min(y + 20, place.rows.last)
            if (!names.isEmpty()) canvas.bright(334 + shift..430 + shift, names)
            buff.icon?.let { icon ->
                val name = BuffSamples.icons.keys.single { it.endsWith("-${icon.number}") }
                if (isInView((y + place.iconY).toInt(), 60)) {
                    canvas.icon(BuffSamples.icons.getValue(name), place.left + shift, y + place.iconY, place.size)
                }
            }
            buff.turns?.takeIf { isInView(y, 26) }?.let { turns ->
                val left = 1000 - 15 * ("$turns".length - 1) + shift
                canvas.word("turn", left - 27, y)
                "$turns".forEachIndexed { i, digit -> canvas.word("$digit", left + 15 * i, y + 1) }
            }
            buff.times?.takeIf { isInView(y + 31, 26) }?.let { times ->
                canvas.word("times", 994 + shift, y + 31)
                "$times".reversed().forEachIndexed { i, digit -> canvas.word("$digit", 979 - 15 * i + shift, y + 32) }
            }
        }

        return canvas.screen
    }

    private val Place.top get() = if (this == Place.Ally) 180 else 235

    @TestFactory
    fun `icons, turns and times`() = Place.entries.flatMap { place ->
        listOf(false, true).map { place to it }
    }.map { (place, isWide) ->
        DynamicTest.dynamicTest("$place $isWide") {
            val buffs = listOf("ATK_UP-300 3T", "GUTS-304 5T 1x", "EVADE-305 12x").map(::seen)
            val screen = window(place, buffs, isWide = isWide)

            assertTrue(reader.isOpen(screen, place))
            assertFalse(reader.isOpen(screen, Place.entries.single { it != place }))
            assertEquals(buffs, assertNotNull(reader.read(screen, place)).buffs)
        }
    }

    @TestFactory
    fun `every number of turns`() = (1..20).map { turns ->
        DynamicTest.dynamicTest("$turns") {
            val buffs = listOf(seen("CHARM-502 ${turns}T ${21 - turns}x"))

            assertEquals(buffs, reader.read(window(Place.Enemy, buffs), Place.Enemy)?.buffs)
        }
    }

    /** Of the window over an ally. @param atk with a space for a digit that is missing */
    private fun corner(atk: String, isWide: Boolean, name: Boolean = true): Pixels {
        val canvas = BuffSamples.Canvas(isWide, 0..60)
        val middle = canvas.width / 2
        atk.reversed().toList().zip(listOf(393, 379, 365, 345, 331)).forEach { (digit, x) ->
            if (digit != ' ') canvas.word("$digit", middle + x, 70)
        }
        if (name) canvas.bright(middle + 266..middle + 305, 73..89)

        return canvas.screen
    }

    @TestFactory
    fun `the ATK of an ally`() = listOf(false, true).flatMap { isWide ->
        listOf("11944", "8932", "12056", "17340", "800").map { isWide to it }
    }.map { (isWide, atk) ->
        DynamicTest.dynamicTest("$atk $isWide") { assertEquals(atk.toInt(), reader.atk(corner(atk, isWide))) }
    }

    @Test
    fun `an ATK that is not clear is none`() {
        // Something covers a digit, no window is open, or it is not what stands there
        assertNull(reader.atk(corner("1 944", isWide = false)))
        assertNull(reader.atk(corner("1194 ", isWide = false)))
        assertNull(reader.atk(corner("", isWide = false)))
        assertNull(reader.atk(corner("11944", isWide = false, name = false)))
        val covered = BuffSamples.Canvas(isWide = false, 0..60)
        covered.bright(640 + 285..640 + 412, 66..95)
        assertNull(reader.atk(covered.screen))
    }

    @Test
    fun `one without an end, and one that is not known`() {
        val endless = listOf(seen("DEF_DOWN-606"), seen("ATK_UP-300"))
        assertEquals(endless, reader.read(window(Place.Ally, endless), Place.Ally)?.buffs)

        val unknown = listOf(seen("? 3T"), seen("STUN-501 1T"))
        assertEquals(unknown, reader.read(window(Place.Ally, unknown), Place.Ally)?.buffs)

        assertEquals(emptyList(), reader.read(window(Place.Enemy, emptyList()), Place.Enemy)?.buffs)
    }

    /** @param steps how far each swipe goes. A list that is at its end doesn't move. */
    private fun all(place: Place, buffs: List<SeenBuff>, vararg steps: Int): List<SeenBuff>? {
        val length = place.top - place.rows.first + buffs.size * BuffWindowReader.PITCH
        val most = max(length - place.rows.count(), 0)
        fun page(offset: Int) = assertNotNull(reader.read(window(place, buffs, min(offset, most)), place))
        val pages = Pages(page(0))
        var offset = 0
        for (step in steps) {
            val isEnd = offset >= most
            offset += step
            assertEquals(!isEnd && step > 0, pages.add(page(offset)) ?: return null)
        }

        return pages.buffs
    }

    @TestFactory
    fun `long lists`() = Place.entries.map { place ->
        DynamicTest.dynamicTest("$place") {
            val different = listOf(
                "ATK_UP-300 3T",
                "ATK_UP-300 3T",
                "EVADE-305 1T",
                "GUTS-304 5T 1x",
                "INVULN+OTHER-311 1T",
                "STUN-501 1T",
                "ATK_UP-300 2T",
                "TAUNT-323 3T",
            ).map(::seen)
            assertEquals(different, all(place, different, 90, 85, 0, 90, 80, 90, 90, 90, 90))

            // Only the place of the rows tells how many there are
            val same = List(8) { seen("ATK_UP-300 3T") }
            assertEquals(same, all(place, same, 90, 85, 0, 90, 80, 90, 90, 90, 90))
        }
    }

    @Test
    fun `nothing can be further down once every icon was found`() {
        val rows = listOf("ATK_UP-300 3T", "ATK_UP-300 1T", "EVADE-305 1T")
        val pages = Pages(Page(rows.map(::seen), 235, Place.Enemy))
        fun icons(vararg names: String) = names.map(BuffSamples::buff)

        assertTrue(pages.hasAll(icons("EVADE-305", "ATK_UP-300", "ATK_UP-300")))
        assertFalse(pages.hasAll(icons("EVADE-305", "ATK_UP-300", "ATK_UP-300", "ATK_UP-300")))
        assertFalse(pages.hasAll(icons("STUN-501", "ATK_UP-300", "ATK_UP-300")))
        // Icons that nobody could read
        assertFalse(pages.hasAll(emptyList()))

        // The row on the battle screen may have no room for more
        val many = List(Place.Enemy.icons + 1) { seen("ATK_UP-300 3T") }
        assertFalse(Pages(Page(many, 235, Place.Enemy)).hasAll(many.map { it.icon!! }))
    }

    @Test
    fun `pages that don't fit together`() {
        fun page(vararg buffs: String) = Page(buffs.map(::seen), 180, Place.Ally)
        val pages = Pages(page("ATK_UP-300 3T", "EVADE-305 1T"))

        assertNull(pages.add(page("ATK_UP-300 3T", "EVADE-305 2T")))
    }

    @Test
    fun `top row slightly clipped at the upper edge`() {
        val buffs = listOf(seen("ATK_UP-300 3T"), seen("EVADE-305 1T"))
        for (place in Place.entries) {
            // Text is inside rows.first, while the icon above it is clipped by a few pixels
            for (offset in 8..12) {
                val page = assertNotNull(reader.read(window(place, buffs, offset = offset), place))
                assertTrue(page.first + place.iconY >= place.rows.first)
            }
        }
    }
}
