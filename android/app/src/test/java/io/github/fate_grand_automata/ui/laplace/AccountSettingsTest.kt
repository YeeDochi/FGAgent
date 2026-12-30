package io.github.fate_grand_automata.ui.laplace

import assertk.assertThat
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import io.github.fate_grand_automata.prefs.PreferencesImpl
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.CompletedRunsHolder
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.util.newPrefs
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.Test

/** From the switches of the settings page to what the scripts ask before they spend something */
class AccountSettingsTest {
    @TempDir
    lateinit var phone: File

    private val prefs by lazy { newPrefs(AccountBook(phone) { emptyMap<String, Any>() }) }
    private val scripts by lazy { PreferencesImpl(prefs, CompletedRunsHolder()) }
    private val switches by lazy { accountSettings(prefs).filterIsInstance<SwitchSetting>().associateBy { it.key } }

    /** By the switch that has to be on for it */
    private fun allowed() = mapOf(
        "story.raise" to scripts.storyRaises,
        "story.materials" to scripts.storyMaterials,
        "story.summon" to scripts.storySummons,
        "story.summon_quartz" to scripts.storyQuartzSummons,
    ).filterValues { it }.keys

    private fun shown() = switches.filterValues { it.toJson().getValue("value").jsonPrimitive.boolean }.keys

    @Test
    fun `a new account may not spend anything`() {
        assertThat(shown()).isEmpty()
        assertThat(allowed()).isEmpty()
        assertThat(RefillResourceEnum.entries.filter { scripts.freeQuestApples[it] > 0 }).isEmpty()
        assertThat(RefillResourceEnum.entries.filter { scripts.storyApples[it] > 0 }).isEmpty()
        assertThat(scripts.storyRevivals).isEqualTo(0)
        assertThat(scripts.storyLastChapter).isEqualTo(0)
    }

    @Test
    fun `the story and the free quests count their apples for themselves`() {
        scripts.storyApples[RefillResourceEnum.Gold] = 3
        scripts.freeQuestApples[RefillResourceEnum.Silver] = 2

        assertThat(scripts.storyApples[RefillResourceEnum.Gold] to scripts.storyApples[RefillResourceEnum.Silver])
            .isEqualTo(3 to 0)
        assertThat(
            scripts.freeQuestApples[RefillResourceEnum.Gold] to scripts.freeQuestApples[RefillResourceEnum.Silver],
        )
            .isEqualTo(0 to 2)
    }

    @Test
    fun `each switch allows only what it says`() {
        val keys = listOf("story.raise", "story.materials", "story.summon", "story.summon_quartz")
        // A new one belongs here too
        assertThat(switches.keys.toList()).isEqualTo(keys)

        for (key in keys) {
            switches.getValue(key).change(JsonPrimitive(true))
            assertThat(allowed(), key).isEqualTo(setOf(key))
            assertThat(shown(), key).isEqualTo(setOf(key))

            switches.getValue(key).change(JsonPrimitive(false))
            assertThat(allowed(), key).isEmpty()
        }
    }
}
