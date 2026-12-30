package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.IScriptMessages
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Location
import io.github.lib_automata.Match
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import kotlin.time.Duration

/** A game that only consists of which pictures of the app can be seen, wherever they are looked for. */
internal class FakeScreens(
    override val prefs: IPreferences = mockk(relaxed = true) {
        every { gameServer } returns GameServer.Kr
    },
) : HarnessApi {
    /** What can be seen now, of [Images] and [Marks] */
    var shown: () -> Set<Enum<*>> = { emptySet() }
    var onTap: (Location) -> Unit = {}
    val log = mutableListOf<String>()

    /** A part of the screen can be found again as long as this picture is there. */
    var part: Enum<*>? = null

    private class Picture(val image: Enum<*>) : Pattern by mockk(relaxed = true)

    override val locations = locations(Size(1920, 1080))
    override val places = places(Size(1920, 1080))
    override val images = mockk<IImageLoader> {
        every { this@mockk[any(), any()] } answers { Picture(firstArg()) }
    }
    override val messages = mockk<IScriptMessages>(relaxed = true)
    override val talk = object : RunTalk {
        override fun say(text: String) {
            log += text
        }

        override fun unclearCards(count: Int) = Unit
    }
    override val pictures = mockk<Pictures> {
        every { this@mockk[any()] } answers { Picture(firstArg()) }
    }

    override fun Region.exists(image: Pattern, timeout: Duration, similarity: Double?) =
        (image as Picture).image in shown()

    override fun Region.findAll(pattern: Pattern, similarity: Double?) =
        if (exists(pattern, Duration.ZERO, similarity)) listOf(Match(this, 1.0)) else emptyList()

    override fun Location.click(times: Int) = onTap(this)

    override fun <T> useSameSnapIn(block: () -> T) = block()

    override fun <T> useColor(block: () -> T) = block()

    /** The time goes by a hundred times as fast. */
    override fun Duration.wait(applyMultiplier: Boolean) = Thread.sleep(inWholeMilliseconds / 100)

    override fun Region.getPattern(tag: String): Pattern = part?.let(::Picture) ?: no()

    override fun Region.waitVanish(image: Pattern, timeout: Duration, similarity: Double?) = no()

    override fun Region.isWhite() = no()

    override fun Region.isBlack() = no()

    override fun Region.detectText(outlinedText: Boolean, upscale: Boolean) = no()

    override fun Map<Pattern, Region>.exists(timeout: Duration, similarity: Double?, requireAll: Boolean) = no()

    private fun no(): Nothing = error("This game can't do that")
}
