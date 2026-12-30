package io.github.fate_grand_automata.ui.laplace

import android.content.ContextWrapper
import assertk.assertThat
import assertk.assertions.containsExactly
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import assertk.assertions.isFalse
import assertk.assertions.isNull
import assertk.assertions.isTrue
import io.github.fate_grand_automata.SupportImageKind
import io.github.fate_grand_automata.prefs.PreferencesImpl
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.CompletedRunsHolder
import io.github.fate_grand_automata.prefs.core.PrefMaker
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.util.MemorySettings
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.Test

class ListedScriptTest {
    @TempDir
    lateinit var folder: File

    private val prefs by lazy {
        val context = object : ContextWrapper(null) {
            private val stored = mutableMapOf<String, MemorySettings>()
            override fun getSharedPreferences(name: String, mode: Int) = stored.getOrPut(name) { MemorySettings() }
        }
        val book = AccountBook(folder) { emptyMap<String, Any>() }
        PreferencesImpl(PrefsCore(PrefMaker(MemorySettings()), book, context), CompletedRunsHolder())
    }

    /** As the files of FGA have it */
    private fun script(vararg values: Pair<String, Any>) =
        prefs.forBattleConfig("id").also { it.import(mapOf(*values)) }

    private val noPictures = emptyMap<SupportImageKind, Set<String>>()

    @Test
    fun `a script is listed with the first line of its notes that says something`() {
        val notes = "\n  \n 흑성배 \n둘째 줄"
        val listed = ListedScript.of(script("autoskill_name" to "QP", "autoskill_notes" to notes))!!

        assertThat(listed.name).isEqualTo("QP")
        assertThat(listed.note).isEqualTo("흑성배")
        // The search looks through all of them
        assertThat(listed.notes).isEqualTo(notes)
        assertThat(listed.usesCommandSpell).isFalse()
    }

    @Test
    fun `a new script without a name is not listed`() {
        assertThat(ListedScript.of(script())).isNull()
    }

    @Test
    fun `a script with Command Spells is marked`() {
        assertThat(ListedScript.of(script("autoskill_cmd" to "a1,4,#,o2,5"))!!.usesCommandSpell).isTrue()
    }

    @Test
    fun `scripts are in the order of FGA's list`() {
        fun listed(name: String, server: GameServer?) = ListedScript(name, name, "", server, emptyList(), false)
        val scripts = listOf(
            listed("b", GameServer.Kr),
            listed("a", GameServer.Kr),
            listed("Z", null),
            listed("c", null),
            listed("d", GameServer.En.Original),
        )

        assertThat(scripts.sortedWith(ListedScript.ORDER).map { it.name }).containsExactly("c", "Z", "d", "a", "b")
    }

    @Test
    fun `pictures that are not here are named with their kind`() {
        val support = script(
            "support_mode" to "Preferred",
            "support_pref_servant_list" to setOf("Merlin", "Waver"),
            "support_pref_ce_list" to setOf("내 예장.png"),
        ).support
        val here = mapOf(SupportImageKind.Servant to setOf("Waver"))

        assertThat(ListedScript.missingPictures(support, here)).containsExactly("서번트 Merlin", "예장 내 예장")
    }

    @Test
    fun `a script that takes the first support needs no pictures`() {
        val support = script(
            "support_mode" to "First",
            "support_fallback" to "First",
            "support_pref_servant_list" to setOf("Merlin"),
        )
            .support

        assertThat(ListedScript.missingPictures(support, noPictures)).isEmpty()
    }
}
