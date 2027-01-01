package io.github.fate_grand_automata.scripts.hud

import io.github.fate_grand_automata.scripts.fgagent.CardMarkReader
import io.github.fate_grand_automata.scripts.fgagent.account.JapaneseSamples
import io.github.lib_automata.Location
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** The windows with the buffs and the marks on the cards of the Japanese game, in a battle on 2027-01-01. */
class JapaneseBuffTest {
    private fun screen(name: String) =
        BattleSamples.load(BattleSamples.local(File("src/test/resources/battle-hud-jp/$name.png")))

    private val window = BuffWindowReader(
        BuffSamples.reader,
        JapaneseSamples.pictures("buff_window"),
        BuffWindowReader.Layout.JAPANESE,
    )

    private fun buffs(name: String) = window.read(screen(name), BuffWindowReader.Place.Ally)?.buffs?.joinToString()

    @Test
    fun `the window of an ally`() {
        val defense = BuffSamples.buff("DEF_UP+DAMAGE_CUT+OTHER-301")
        val invincible = BuffSamples.buff("INVULN+OTHER-311")

        for (name in listOf("buffs_one", "buffs_two", "buffs_three")) {
            assertTrue(window.isOpen(screen(name), BuffWindowReader.Place.Ally), name)
        }
        assertEquals("$defense 2T", buffs("buffs_one"))
        assertEquals("$defense 2T, ${BuffSamples.buff("OTHER-325")} 2T, $invincible 1T", buffs("buffs_three"))
        assertEquals("$defense 3T, ${BuffSamples.buff("OTHER-325")} 3T", buffs("buffs_two"))
        assertEquals(listOf(4046, 13944), listOf("buffs_one", "buffs_two").map { window.atk(screen(it)) })
    }

    /** Ten buffs, of which five are in view. Some of them also count how often they work. */
    @Test
    fun `a long list`() {
        val first = window.read(screen("buffs_long"), BuffWindowReader.Place.Ally)!!

        assertEquals(
            listOf(3 to null, 3 to 1, 3 to 2, 3 to null, 3 to null),
            first.buffs.map { it.turns to it.times },
        )
        assertEquals(listOf(310, 348, 311, 303, 321), first.buffs.map { it.icon?.number })
        assertTrue(first.isFull)
        assertEquals(15140, window.atk(screen("buffs_long")))
        assertEquals(listOf(3, 3, 3, 3), buffsOf("buffs_long_end").map { it.turns })
    }

    private fun buffsOf(name: String) = window.read(screen(name), BuffWindowReader.Place.Ally)!!.buffs

    private val codePictures
        get() = listOf("Kr", "Jp").flatMap { File("../app/src/main/assets/$it/command_codes").listFiles()!!.toList() }
            .associate { it.nameWithoutExtension to BattleSamples.load(it) }

    @Test
    fun `the codes on the cards`() {
        val codes = CardMarkReader(emptyMap(), codePictures)

        println("codes " + codes.bigCodes(screen("cards_codes"), 1280))
    }

    @Test
    fun `the window of an enemy without buffs`() {
        val screen = screen("buffs_none")

        assertTrue(window.isOpen(screen, BuffWindowReader.Place.Enemy))
        assertEquals(emptyList(), window.read(screen, BuffWindowReader.Place.Enemy)?.buffs)
    }

    @Test
    fun `the window of an enemy`() {
        val seen = window.read(screen("buffs_enemy"), BuffWindowReader.Place.Enemy)?.buffs

        assertEquals(listOf(1 to null, 3 to null), seen?.map { it.turns to it.times })
    }

    @Test
    fun `the icons of buffs`() {
        val layout = BuffSamples.layout(isWide = false)

        assertEquals(
            listOf(listOf(301), listOf(301), listOf(301, 325, 311)),
            (0..2).map { slot -> BuffSamples.reader.ofAlly(screen("buff_icons"), layout, slot).map { it.number } },
        )
    }

    @Test
    fun `the stars of the cards`() {
        val reader = CardMarkReader(JapaneseSamples.pictures("crit_digits"), emptyMap())

        assertEquals(listOf<Int?>(0, 6, 5, 0, 2), reader.bigStars(screen("cards_big"), 1280))
        assertEquals(listOf<Int?>(6, 4, 6, 8, 9), reader.bigStars(screen("cards_big_more"), 1280))
        assertEquals(
            listOf<Int?>(6, 4, 6, 8, 9),
            reader.smallStars(screen("cards_small_more"), Location(2300, 1200)),
        )
        for (name in listOf("cards_small", "buff_icons")) {
            assertEquals(listOf<Int?>(0, 6, 5, 0, 2), reader.smallStars(screen(name), Location(2300, 1200)), name)
        }
    }
}
