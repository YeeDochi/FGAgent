package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals

/** The party screen has to read the same here as in FGAgent (`python -m harness.port_account party`). */
class PartyParityTest {
    private val readers by lazy { PartyReaders.of(AccountSamples.readers, AccountSamples.pictures("item_digits")) }

    @TestFactory
    fun parties() = AccountSamples.each("parties") { (file, number, cancel, words) ->
        val picture = AccountSamples.picture(file)
        val seen = listOf(
            "select" to MenuWord.Select,
            "support" to MenuWord.Support,
        ).joinToString(" ") { (name, word) ->
            "$name:" + PLACES.filter { readers.menus.isInPlace(picture, word, it) }.joinToString(",")
        }

        assertEquals(number.toIntOrNull(), picture.partyNumber())
        assertEquals(cancel == "cancel", readers.menus.find(picture, MenuMark.CancelChanges) != null)
        assertEquals(words, seen)
    }

    /** Those before a battle, in both sizes. After a scene the button says something else. */
    @TestFactory
    fun beforeBattles(): List<DynamicTest> {
        val reader = LiveBattlePartyReader(
            listOf("start_quest", "start_quest_small", "start_battle").map { BattleSamples.asset("Kr/$it.png") },
            PartyScreenReader(AccountSamples.pictures("party_digits")),
        )
        val shown = listOf("before" to true, "before_wide" to true, "after_scene" to true, "changed_wide" to false)

        return shown.map { (name, isShown) ->
            DynamicTest.dynamicTest(name) {
                val picture = AccountSamples.picture("battle_party_$name.png")

                assertEquals(isShown, reader.isShown(picture))
                assertEquals(!isShown, readers.menus.find(picture, MenuMark.CancelChanges) != null)
                assertEquals(2, reader.support(picture))
                assertEquals(null, readers.menus.find(picture, MenuMark.TitleParty))
            }
        } + AccountSamples.lines("parties").map { it.substringBefore('\t') }.map { file ->
            // One of them is from before a battle too
            DynamicTest.dynamicTest(file) {
                assertEquals(file == "parties-01.png", reader.isShown(AccountSamples.picture(file)))
            }
        }
    }

    @TestFactory
    fun lists() = AccountSamples.each("party_lists") { (file, kind, cost, tiles) ->
        val picture = AccountSamples.picture(file)
        val layout = if (kind == "ces") ListLayout.PartyCraftEssences else ListLayout.PartyServants

        assertEquals(cost.split("/").map { it.toInt() }, readers.cost(picture)?.let { listOf(it.used, it.limit) })
        assertEquals(
            tiles.replace(" | ", "\n"),
            readers.cards(picture, layout).joinToString("\n", transform = AccountSamples::text),
        )
    }
}
