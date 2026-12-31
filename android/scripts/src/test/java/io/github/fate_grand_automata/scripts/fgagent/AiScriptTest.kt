package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.AiScript.Screen
import io.github.fate_grand_automata.scripts.fgagent.FakeRun.At
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertTrue
import kotlin.time.Duration
import kotlin.time.Duration.Companion.minutes
import kotlin.time.Duration.Companion.seconds

/** What all runs of the model have in common */
class AiScriptTest {
    /** A run that only closes what comes up, and is over in the menus */
    private fun FakeRun.end(patience: Duration = 1.minutes) = end(
        object : AiScript(mockk(), screens, parts, Screen.entries.toSet()) {
            override val patience = patience

            override fun on(screen: Screen): ExitReason? {
                if (screen == Screen.Menu) return ExitReason.NoStoryQuest
                pass(screen)

                return null
            }
        },
    )

    private fun lost(end: AiScript.ExitException) = assertIs<ExitReason.ScreenLost>(end.reason).cause!!.message!!

    @Test
    fun `a battle that never ends is given up`() {
        val game = FakeRun(At.Battle, BattleSetup(listOf("2", "17", "37"), maxTurns = 3))
        game.after = {
            check(it < 10) { "It goes on and on" }
            listOf(At.Battle)
        }
        val end = game.end()

        assertEquals(ExitReason.TooManyTurns, end.reason)
        assertEquals(listOf(3, 3, 0), listOf(game.attacks, end.turns, end.wins))
        assertEquals(emptyList(), game.taps)
    }

    @Test
    fun `a battle goes on after the party was revived`() {
        val game = FakeRun(At.Battle)
        game.after = { if (it < 3) listOf(At.Defeat) else listOf(At.Results, At.Menu) }
        val states = mutableListOf<AiBattleState?>()
        val end = game.end(
            object : AiScript(mockk(), game.screens, game.parts, Screen.entries.toSet()) {
                override fun revives(last: AiBattleState?): Boolean {
                    states += last
                    game.go(At.Battle)

                    return true
                }

                override fun on(screen: Screen): ExitReason? {
                    if (screen == Screen.Menu) return ExitReason.NoStoryQuest
                    pass(screen)

                    return null
                }
            },
        )

        assertEquals(listOf(3, 1), listOf(end.turns, end.wins))
        // They are those of one battle
        assertEquals(listOf(1, 2), states.map { it?.turn })
        assertContains(game.screens.log, "Won in 3 turns")
        // Somebody else may be in front now
        verify(exactly = 3) { game.parts.party.inBattle(any(), any()) }
        verify(exactly = 3) { game.parts.game.start(any()) }
        assertEquals(listOf(0), game.models.begun)
    }

    @Test
    fun `the model hears of every battle that begins`() {
        val game = FakeRun(At.Battle)
        game.after = { if (it < 3) listOf(At.Results, At.Battle) else listOf(At.Results, At.Menu) }

        assertEquals(3, game.end().wins)
        // Before it is asked anything about that battle
        val turns = game.models.asked.size / 3
        assertTrue(turns > 0)
        assertEquals(listOf(0, turns, 2 * turns), game.models.begun)
    }

    @Test
    fun `friend requests are declined`() {
        val game = FakeRun(At.Battle)
        game.after = { listOf(At.Results, At.FriendRequest, At.Menu) }

        assertEquals(1, game.end().wins)
        assertEquals(
            listOf(game.screens.locations.resultFriendRequestRejectClick),
            game.taps.filter { (at, _) -> at == At.FriendRequest }.map { it.second },
        )
    }

    /** The question comes up over the scene, or in its place. */
    @Test
    fun `a scene is skipped`() {
        for (question in listOf(At.Scene, At.Unknown)) {
            val game = FakeRun(At.Scene)
            val (skip, yes) = game.screens.locations.run { menuStorySkipClick to menuStorySkipYesClick }
            game.onTap = { if (it == skip) game.go(question) else game.go(At.Menu) }
            game.end()

            assertEquals(listOf(skip, yes), game.taps.map { it.second })
        }
    }

    @Test
    fun `nobody says yes if it was no scene`() {
        for (other in listOf(At.Battle, At.Menu, At.Drops)) {
            val game = FakeRun(At.Scene)
            game.after = { listOf(At.Menu) }
            game.onTap = { game.go(if (game.at == At.Scene) other else At.Menu) }
            game.end()

            assertEquals(At.Scene to game.screens.locations.menuStorySkipClick, game.taps.first())
            assertTrue(game.screens.locations.menuStorySkipYesClick !in game.taps.map { it.second }, "$other")
        }
    }

    @Test
    fun `a screen that does not go away is not tapped forever`() {
        val game = FakeRun(At.RankUp)
        game.onTap = {}

        assertContains(lost(game.end()), "Can't get past: RankUp")
        assertEquals(Screen.RankUp.maxVisits, game.taps.size)
    }

    /** Each of them is new when it comes, so their visits don't add up. */
    @Test
    fun `nor are two screens that take turns`() {
        val game = FakeRun(At.RankUp)
        game.onTap = { game.go(if (game.at == At.RankUp) At.Drops else At.RankUp) }

        assertContains(lost(game.end()), "Can't get past")
        assertEquals(120, game.taps.size)
    }

    @Test
    fun `a quest that does not start is not started forever`() {
        val game = FakeRun(At.Party)

        assertContains(lost(game.end()), "does not start")
        verify(exactly = 4) { game.questStart.start(any()) }
        assertEquals(emptyList(), game.taps)
    }

    @Test
    fun `after a lost connection the run goes on`() {
        val game = FakeRun(At.Battle)
        game.after = { listOf(At.Offline, At.Offline, At.Results, At.Menu) }

        assertEquals(1, game.end().wins)
        assertEquals(
            List(2) { game.screens.locations.retryRegion.center },
            game.taps.filter { (at, _) -> at == At.Offline }.map { it.second },
        )
    }

    /** Otherwise the results are tapped again and again behind the question. */
    @Test
    fun `it tries again although the screen behind the question is in view`() {
        val game = FakeRun(At.Battle)
        game.after = { listOf(At.OfflineResults, At.Results, At.Menu) }

        assertEquals(1, game.end().wins)
        assertEquals(
            listOf(game.screens.locations.retryRegion.center),
            game.taps.filter { (at, _) -> at == At.OfflineResults }.map { it.second },
        )
    }

    @Test
    fun `nothing is tapped on a defeat, whatever covers it`() {
        val game = FakeRun(At.Battle)
        game.after = { listOf(At.OfflineDefeat) }

        assertEquals(ExitReason.Defeated, game.end().reason)
        assertEquals(emptyList(), game.taps)
    }

    @Test
    fun `a connection that does not come back ends it`() {
        val game = FakeRun(At.Offline)
        game.onTap = { check(game.taps.size < 200) { "It goes on and on" } }

        assertContains(lost(game.end(patience = 1.seconds)), "No known screen")
        assertTrue(game.taps.size > 1)
        assertEquals(setOf(At.Offline to game.screens.locations.retryRegion.center), game.taps.toSet())
    }
}
