package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuScreen
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Size
import org.junit.jupiter.api.assertThrows
import java.io.File
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/** The fence over real screens. One that is taken for a defeat or for the window for AP would end a run that is fine. */
class FenceSamplesTest {
    @Test
    fun `no other screen looks like a defeat or like the window for AP`() {
        val folders = listOf("battle-hud", "menus", "account").map { File("src/test/resources/$it") }
        folders.forEach { BattleSamples.local(it.resolve("any")) }
        val files = folders.flatMap { it.listFiles { file -> file.extension == "png" }!!.toList() }
            .filterNot { it.name in AP_WINDOWS || it.name in DEFEAT }

        val wrong = files.parallelStream().map { file ->
            // Some are gray
            val screen = BattleSamples.load(file, if (ImageIO.read(file).raster.numBands < 3) 1 else 3)
            // The others are only a part of one
            if (screen.height < 720) return@map null
            val places = locations(Size(screen.width, screen.height))
            val seen = listOfNotNull(
                screen.find(Images.Withdraw, places.withdrawRegion)?.let { "withdraw" },
                screen.find(Images.Stamina, places.staminaScreenRegion)?.let { "AP" },
            )
            "${file.name}: $seen".takeIf { seen.isNotEmpty() }
        }.toList().filterNotNull()

        assertTrue(files.size > 300, "Only ${files.size} screens")
        assertEquals(emptyList(), wrong)
    }

    @Test
    fun `the row of Saint Quartz is the only one that is refused`() {
        val (top, end) = AP_WINDOWS.take(2).map { AccountSamples.picture(it, RunActivity.NextQuest) }
        val places = locations(Size(top.screen.width, top.screen.height))
        val quartz = assertNotNull(top.screen.find(Images.Stamina, places.staminaScreenRegion))
        // At the end of the list, the row of silver apples is where that of Saint Quartz was
        assertNull(end.screen.find(Images.Stamina, places.staminaScreenRegion))

        val middle = top.stage.width / 2
        val row = quartz.region.center.y * 3 / 4
        val atTop = fenceOver(top)
        for (x in listOf(-500, 0, 500)) assertThrows<ForbiddenTapException> { atTop.check(middle + x, row) }
        for (y in listOf(485, 707)) atTop.check(middle - 110, y)
        atTop.check(middle + 562, 225)
        fenceOver(end).check(middle - 110, 302)
    }

    /** With no Command Spells left, Saint Quartz is offered beside Withdraw, and Cancel hides that button in the dialog. */
    @Test
    fun `a real defeat only allows to withdraw`() {
        val defeat = AccountSamples.picture(DEFEAT[0], RunActivity.NextQuest)
        for ((x, y) in listOf(1280 to 487, 1324 to 540, 952 to 855)) {
            assertThrows<ForbiddenTapException> { fenceOver(defeat).check(x, y) }
        }
        fenceOver(defeat).check(650, 487)

        // In the story, there are also buttons for Command Spells and for the stones that only revive
        val story = AccountSamples.picture(DEFEAT[2], RunActivity.NextQuest)
        for ((x, y) in listOf(496 to 456, 966 to 456, 1434 to 456, 1324 to 540, 952 to 855)) {
            assertThrows<ForbiddenTapException>("$x, $y") { fenceOver(story).check(x, y) }
        }
        fenceOver(story).check(966, 598)
    }

    private fun fenceOver(picture: MenuPicture) = ScreenFence(
        object : MenuScreen {
            override val stage = picture.stage
            override fun look() = picture
            override fun tap(x: Int, y: Int) = Unit
            override fun swipe(x: Int, fromY: Int, toY: Int) = Unit
            override fun wait(duration: Duration) = Unit
        },
    )

    private companion object {
        /** The last one came up over a map. */
        val DEFEAT = (0..2).map { "defeat-0$it.png" }

        val AP_WINDOWS = (0..2).map { "apples-0$it.png" } + "free_quests-07.png"
    }
}
