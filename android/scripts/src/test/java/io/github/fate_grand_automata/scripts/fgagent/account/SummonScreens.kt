package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.every
import io.mockk.mockk
import kotlin.math.roundToInt

/** The app in front of a [SummonWalkTest.SummonPhone]: with the pictures of the app, and with real taps up to the finger. */
internal class SummonScreens(
    private val phone: SummonWalkTest.SummonPhone,
    prefs: IPreferences,
    private val fake: FakeScreens = FakeScreens(prefs),
) : HarnessApi by fake {
    private class Picture(private val pixels: Pixels) : Pattern by mockk(relaxed = true) {
        override fun pixels() = pixels
        override fun close() = Unit
    }

    override val images = mockk<IImageLoader> {
        every { get(any(), any()) } answers {
            val image = firstArg<Images>()
            if (image == Images.FriendSummon) Picture(FRIEND_POINTS) else fake.images[image, secondArg<GameServer?>()]
        }
    }
    override val pictures = mockk<Pictures> {
        every { this@mockk[any()] } answers { fake.pictures[firstArg()] }
        every { folder(any(), any()) } answers {
            AccountSamples.pictures(firstArg()).mapValues { (_, pixels) -> Picture(pixels) }
        }
    }

    init {
        fake.shown = {
            setOfNotNull(
                Images.Menu.takeIf { phone.hasMenu },
                Images.InventoryFull.takeIf { phone.at == "full" },
            )
        }
        fake.onTap = { phone.tap((it.x * TO_MENU).roundToInt(), (it.y * TO_MENU).roundToInt()) }
    }

    val screen = LiveMenuScreen(
        this,
        hud = mockk<BattleHudReader> { every { screenshot() } answers { phone.look().screen } },
        swiper = mockk(),
    )

    private companion object {
        /** What [LiveMenuScreen] does the other way round */
        const val TO_MENU = 3 / 4.0
        val FRIEND_POINTS by lazy { BattleSamples.asset("En/friend_summon.png") }
    }
}
