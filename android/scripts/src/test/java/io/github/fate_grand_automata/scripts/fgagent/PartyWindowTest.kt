package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.AiScript.Screen
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.locations.Locations
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import org.junit.jupiter.api.TestFactory
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** What the game says and asks before a quest that has rules for the party, on both shapes of screen */
class PartyWindowTest {
    private enum class Mark(
        val file: String,
        val region: LaplaceLocations.(Locations) -> Region,
        val minSimilarity: Double = MIN_SIMILARITY,
    ) {
        Start("start_battle", { startQuestRegion }),
        Notice("notice_close", { noticeCloseRegion }),
        Rules("notice_close", { rulesCloseRegion }),
        AutoParty("auto_party", { autoPartyRegion }),
        Confirm("confirm_party", { startQuestRegion }),
        Stop("stop_question", { stopQuestionRegion }),
        StartQuestion("start_question", { startQuestionRegion }, MIN_START_QUESTION),
        StartScene("start_scene_question", { startQuestionRegion }, MIN_START_QUESTION),

        // Also the news about missions, after the title
        InterludeEnd("close", { it.interludeEndScreenClose }),
        ToTitle("to_title", { toTitleRegion }),
        ContinueBattle("continue_battle", { continueBattleRegion }),
        Title("title_link", { titleLinkRegion }),
    }

    @TestFactory
    fun `marks of the windows`() = AccountSamples.each("party-windows") { (file, expected) ->
        val screen = BattleSamples.screen(
            BattleSamples.local(AccountSamples.folder.resolve(file)),
            RunActivity.Party,
        )
        val size = Size(screen.width, screen.height)
        val places = places(size)
        val locations = locations(size)

        val seen = Mark.entries.filter { mark ->
            val score = screen.score(BattleSamples.asset("Kr/${mark.file}.png"), mark.region(places, locations))

            score > mark.minSimilarity
        }

        assertEquals(expected, seen.joinToString(" "))
    }

    /** The button below the question looks like the one that closes the rules, and the party can be seen behind both. */
    @Test
    fun `the question comes before the rules and the party`() {
        assertTrue(Screen.AutoParty < Screen.PartyRules && Screen.PartyRules < Screen.Party)
    }

    /** The game can go to its title from anywhere, and what was there before can be seen behind the window that says so. */
    @Test
    fun `the way to the title comes before all other screens`() {
        assertEquals(listOf(Screen.ToTitle, Screen.ContinueBattle, Screen.Title), Screen.entries.take(3))
    }

    private companion object {
        const val MIN_SIMILARITY = .8
    }
}
