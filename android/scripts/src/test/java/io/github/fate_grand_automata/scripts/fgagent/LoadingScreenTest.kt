package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.LoadingScreen.Companion.isAlmostBlack
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.safety.find
import io.github.lib_automata.Pixels
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

class LoadingScreenTest {
    /** @param dark share of the pixels that are black */
    private fun picture(dark: Double) = Pixels(100, 10, ByteArray(1000) { if (it < dark * 1000) 5 else 200.toByte() })

    @Test
    fun `only a black screen is almost black`() {
        assertTrue(picture(dark = 0.97).isAlmostBlack())
        assertFalse(picture(dark = 0.71).isAlmostBlack())
    }

    /** This and all other pictures of the menus are only on some PCs. */
    @Test
    fun `the word TIPS is only on the loading screen`() {
        val folder = BattleSamples.local(File("src/test/resources/menus/loading-00.png")).parentFile
        val seen = folder.listFiles { file -> file.extension == "png" }!!.filter { file ->
            val screen = BattleSamples.load(file)
            screen.height >= 720 && screen.find(
                Marks.LoadingTips,
                places(Size(screen.width, screen.height)).loadingTipsRegion,
            ) != null
        }

        assertEquals(folder.listFiles { file -> file.name.startsWith("loading-") }!!.toList(), seen)
    }

    /** A run that has to wait for the Terminal, and may wait for a second */
    private fun end(loadsFor: Duration, unknownFor: Duration): AiScript.ExitException {
        val screens = FakeScreens()
        val start = TimeSource.Monotonic.markNow()
        screens.shown = {
            if (start.elapsedNow() < loadsFor + unknownFor) emptySet() else setOf(Images.Menu)
        }
        val parts = AiParts(
            files = mockk(relaxed = true) {
                every { checkAccount() } returns Unit
                every { setup() } returns null
                every { storyBattles } returns emptyList()
            },
            models = CheckedModels(FakeModels()),
            game = mockk(relaxed = true),
            caster = mockk(),
            questStart = mockk(),
            party = mockk(),
            connectionRetry = mockk { every { needsToRetry() } returns false },
            button = mockk(relaxed = true),
            windows = mockk(),
            loading = mockk { every { isShown() } answers { start.elapsedNow() < loadsFor } },
            battles = mockk { every { finder(any(), any()) } answers { StoryFinder(firstArg()) } },
        )
        val run = object : AiScript(mockk(), screens, parts, setOf(Screen.Menu)) {
            override val patience = 1.seconds
            override fun on(screen: Screen) = ExitReason.NoStoryQuest
        }

        return assertFailsWith<AiScript.ExitException> { run.script() }
    }

    @Test
    fun `what comes after it has its full time`() =
        assertEquals(ExitReason.NoStoryQuest, end(loadsFor = 700.milliseconds, unknownFor = 500.milliseconds).reason)

    @Test
    fun `it may not last forever`() {
        val reason = assertIs<ExitReason.ScreenLost>(end(loadsFor = 1.5.seconds, unknownFor = Duration.ZERO).reason)

        assertContains(reason.cause!!.message!!, "loading")
    }

    @Test
    fun `any other unknown screen ends the run`() {
        val reason = assertIs<ExitReason.ScreenLost>(end(loadsFor = Duration.ZERO, unknownFor = 1.5.seconds).reason)

        assertContains(reason.cause!!.message!!, "No known screen")
    }
}
