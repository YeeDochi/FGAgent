package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Reads the account of a [MenuScreen], without a phone */
internal abstract class ScannerTest {
    protected class Picture(private val pixels: Pixels) : Pattern by mockk(relaxed = true) {
        override fun pixels() = pixels
        override fun close() = Unit
    }

    protected val saves = mutableListOf<Account>()
    protected var account = Account()
    protected val app = FakeScreens().apply {
        every { pictures.folder(any(), any()) } answers {
            PICTURES.getOrPut(firstArg()) { load(firstArg(), isColor = secondArg()) }
                .mapValues { (_, pixels) -> Picture(pixels) }
        }
    }
    protected val button = object : RunButton {
        override var status: RunStatus? = null
        override var scan: ScanReport? = null
    }

    protected fun scanner(phone: MenuScreen, read: Set<AccountValue> = emptySet()) = AccountScanner(
        app,
        screen = mockk(relaxUnitFun = true) {
            every { stage } returns phone.stage
            every { look() } answers { phone.look() }
            every { tap(any(), any()) } answers { phone.tap(firstArg(), secondArg()) }
        },
        files = mockk {
            every { catalog } returns AccountSamples.catalog
            every { craftEssenceFaces } returns mockk<FaceBook>()
            every { materialFaces } returns mockk<FaceBook>()
            every { values } returns read
            every { account() } answers { account }
            every { save(any()) } answers {
                account = firstArg()
                saves += account
            }
        },
        mockk<AiFiles> { every { faces } returns AccountSamples.faces },
        button,
        finder = mockk(),
    )

    protected val servants = listOf(OwnedServant(5, 90, 90), OwnedServant(77, 60, 90), OwnedServant(2, 40, 90))

    private companion object {
        val PICTURES = mutableMapOf<String, Map<String, Pixels>>()

        fun load(folder: String, isColor: Boolean) = if (isColor) {
            File("../app/src/main/assets/Kr/$folder").listFiles()!!
                .associate { it.nameWithoutExtension to BattleSamples.load(it) }
        } else {
            AccountSamples.pictures(folder)
        }
    }
}
