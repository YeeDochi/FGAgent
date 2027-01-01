package io.github.fate_grand_automata.ui.laplace

import android.content.ContextWrapper
import assertk.assertThat
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import assertk.assertions.isNotNull
import assertk.assertions.isTrue
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.data.GameDataUpdates
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefMaker
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.runner.OverlayButton
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.MemorySettings
import io.github.fate_grand_automata.util.ModelPicks
import io.mockk.every
import io.mockk.mockk
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.Test

class LaplaceApiTest {
    @TempDir
    lateinit var folder: File

    private val stored = MemorySettings()

    private val api by lazy {
        val context = ContextWrapper(null)
        val book = AccountBook(folder) { emptyMap<String, Any>() }
        val prefs = PrefsCore(PrefMaker(stored), book, context)
        val data = GameData(context, mockk { every { gameServer } returns GameServer.Kr })
        val files = AndroidAiFiles(context, data, book, ModelPicks(context, prefs))
        val accounts = AndroidAccountFiles(context, data, book)
        val button = OverlayButton()
        val mock = MockBattle(files, accounts, prefs, data)

        LaplaceApi(prefs, files, accounts, mock, button, data, GameDataUpdates(context, data, button)) {
            error("Nothing here needs FGA")
        }
    }

    private object NoPhone : Phone {
        override val steps get() = no()
        override val isServiceOn get() = no()
        override val settings get() = no()
        override fun start() = no()
        override fun stop() = no()
        override fun doStep(key: String) = no()
        override fun doAction(key: String) = no()
        override fun openScript(id: String) = no()

        private fun no(): Nothing = error("Nothing here needs the phone")
    }

    /** With the words of AGENTS.md. The player reads them at the end of the settings. */
    @Test
    fun `the player is told everything that is never done`() {
        for (never in listOf("성정석", "과금", "매각", "성배", "전승결정", "컨티뉴")) {
            assertThat(LaplaceApi.LOCKED.find { never in it }, never).isNotNull()
        }
    }

    /** The licence of FGA has to be in every copy of what is made from it. */
    @Test
    fun `the licence of FGA comes with the app`() {
        val texts = LaplaceApi.LICENSES.files.map { File("src/main/assets/laplace", it).readText() }

        assertThat(texts.first()).isEqualTo(File("../LICENSE").readText())
        assertThat(texts.all { "Copyright" in it }).isTrue()
    }

    /** Neither what is locked nor FGA's own settings, which are kept in the same place */
    @Test
    fun `the page can't change a setting that it doesn't show`() {
        for (key in listOf("story.grail", "story_quartz_summons", "withdraw_enabled")) {
            val changes = buildJsonObject { putJsonObject("changes") { put(key, true) } }
            val answer = runBlocking { api.answer("settings", changes, NoPhone) }

            assertThat(answer["error"]?.jsonPrimitive?.content).isEqualTo("앱에서 바꿀 수 없는 설정입니다: $key")
        }
        assertThat(stored.all).isEmpty()
    }
}
