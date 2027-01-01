package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.PartyNumberReader
import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces
import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.JapaneseSamples
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CancelChanges
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.ConfirmCancel
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseServant
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleParty
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** The party screen of the Japanese game and its lists */
class JapanesePartyTest {
    private val readers by lazy { PartyReaders.of(JapaneseSamples.readers, JapaneseSamples.pictures("item_digits")) }
    private val menus get() = readers.menus

    @TestFactory
    fun marks() = mapOf(
        "party1" to setOf(TitleParty),
        "party15" to setOf(TitleParty),
        "party_changed" to setOf(CancelChanges),
        "party_worn" to setOf(CancelChanges),
        // A part of the button is beside the window
        "party_cancel" to setOf(CancelChanges, ConfirmCancel),
        "choose_servant" to setOf(TitleChooseServant),
        "choose_servant_eight" to setOf(TitleChooseServant),
        "choose_ce" to setOf(TitleChooseCraftEssence),
        "choose_ce_eight" to setOf(TitleChooseCraftEssence),
    ).map { (name, marks) ->
        DynamicTest.dynamicTest(name) {
            val picture = JapaneseSamples.picture(name)
            val others = setOf(CancelChanges, ConfirmCancel) + MenuMark.titles

            assertEquals(marks, others.filter { menus.find(picture, it) != null }.toSet())
        }
    }

    @Test
    fun `places and numbers of parties`() {
        fun words(name: String, word: MenuWord) = JapaneseSamples.picture(name).let { picture ->
            PLACES.filter { menus.isInPlace(picture, word, it) }
        }
        assertEquals(listOf(3, 4, 5), words("party1", MenuWord.Select))
        assertEquals(listOf(2), words("party1", MenuWord.Support))
        assertEquals(listOf(0, 1), words("party1", MenuWord.NoCraftEssence))
        assertEquals(emptyList(), words("party_worn", MenuWord.NoCraftEssence))
        assertEquals(listOf(0, 1, 3, 4, 5), words("party15", MenuWord.Select))
        assertEquals(1, JapaneseSamples.picture("party1").partyNumber())
        assertEquals(15, JapaneseSamples.picture("party15").partyNumber())
        for (place in listOf(0, 1)) {
            val at = assertNotNull(menus.findPlace(JapaneseSamples.picture("party1"), place))
            assertEquals(true, abs(at.x - PLACE_X[place]) <= 3 && abs(at.y - 457) <= 3, "$at")
        }
    }

    @Test
    fun buttons() {
        fun find(name: String, word: MenuWord, rows: IntRange = 900..1080) =
            menus.find(JapaneseSamples.picture(name), word, rows)

        assertNotNull(find("party_changed", MenuWord.PartyOk))
        assertNotNull(find("party1", MenuWord.ChangeOrder))
        assertNull(find("party_changed", MenuWord.ChangeOrder))
        val button = assertNotNull(find("choose_servant_eight", MenuWord.TakeOut, ListLayout.PartyServants.view))
        assertEquals(true, abs(button.x - 234) <= 3 && abs(button.y - 464) <= 3, "$button")
        assertNull(find("choose_ce", MenuWord.TakeOut, ListLayout.PartyServants.view))
    }

    @TestFactory
    fun costs() = mapOf(
        "choose_servant" to PartyCost(12, 59),
        "choose_servant_eight" to PartyCost(21, 59),
        "choose_ce" to PartyCost(12, 59),
        "choose_ce_eight" to PartyCost(21, 59),
    ).map { (name, cost) ->
        DynamicTest.dynamicTest(name) { assertEquals(cost, readers.cost(JapaneseSamples.picture(name))) }
    }

    @Test
    fun lists() {
        fun cards(name: String, layout: ListLayout) = readers.cards(JapaneseSamples.picture(name), layout)
            .map { "${it.card?.number} ${it.level}/${it.maxLevel} ${it.isInParty}" }

        assertEquals(
            listOf("245 15/40 true") + listOf(71, 23, 35, 56, 55, 49, 1).map { "$it 1/30 false" },
            cards("choose_servant_eight", ListLayout.PartyServants),
        )
        assertEquals(
            listOf("74 1/20 true", "27 1/20 false", "93 1/20 false", "37 1/20 false"),
            cards("choose_ce_eight", ListLayout.PartyCraftEssences),
        )
    }

    /** At the size at which the app looks at it */
    @Test
    fun `who is there`() {
        val marks = JapaneseSamples.pictures("marks")
        val reader = PartyScreenReader(
            JapaneseSamples.pictures("party_digits"),
            PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code")),
            PartyNumberReader(
                JapaneseSamples.pictures("party_stat_digits"),
                JapaneseSamples.pictures("party_level_digits"),
            ),
        )
        fun read(name: String) = JapaneseSamples.picture(name).screen.let { reader.read(it, centerX = it.width) }
        val party = read("party1_720")

        // In the menu, the blue place of the support looks like somebody
        assertEquals(listOf(0, 1, 2), party.places)
        assertEquals(
            listOf("1 1854 1261 [1, 1, 1] 1", "15 4337 3846 [1, 1, 1] 1"),
            listOf(0, 1).map { place ->
                party.levels.getValue(place).run { "$level $hp $atk $skills $np" }
            },
        )
        assertEquals(listOf(2, 3), read("party_worn_720").places)
    }
}
