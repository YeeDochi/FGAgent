package io.github.fate_grand_automata.prefs

import android.content.ContextWrapper
import android.content.SharedPreferences
import android.content.SharedPreferences.OnSharedPreferenceChangeListener
import assertk.assertThat
import assertk.assertions.containsExactly
import assertk.assertions.isEmpty
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefMaker
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.Test

class PerServerConfigPrefsTest {
    @TempDir
    lateinit var phone: File

    /** As the settings of the Korean server were left by FGA or by an older version of the app */
    private fun settings(refills: Set<String>): PerServerConfigPrefs {
        val stored = MemorySettings().apply { putStringSet("refill_resource_x", refills) }
        val context = object : ContextWrapper(null) {
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences = stored
        }
        val core = PrefsCore(PrefMaker(MemorySettings()), AccountBook(phone) { emptyMap<String, Any>() }, context)

        return PerServerConfigPrefs(GameServer.Kr, core)
    }

    @Test
    fun `Saint Quartz in old settings is left out, and the apples stay`() {
        assertThat(settings(setOf("SQ", "Gold", "Copper")).resources)
            .containsExactly(RefillResourceEnum.Copper, RefillResourceEnum.Gold)
    }

    @Test
    fun `it can't be chosen either`() {
        val settings = settings(setOf("Gold"))
        settings.updateResources(setOf(RefillResourceEnum.SQ))

        assertThat(settings.resources).isEmpty()
    }

    /** The settings of Android without Android */
    private class MemorySettings :
        SharedPreferences,
        SharedPreferences.Editor {
        private val values = mutableMapOf<String, Any?>()

        @Suppress("UNCHECKED_CAST")
        private fun <T> get(key: String?, default: T) = values[key] as T? ?: default

        private fun put(key: String?, value: Any?) = apply { values[key!!] = value }

        override fun getAll() = values
        override fun getString(key: String?, default: String?) = get(key, default)
        override fun getStringSet(key: String?, default: Set<String>?) = get(key, default)
        override fun getInt(key: String?, default: Int) = get(key, default)
        override fun getLong(key: String?, default: Long) = get(key, default)
        override fun getFloat(key: String?, default: Float) = get(key, default)
        override fun getBoolean(key: String?, default: Boolean) = get(key, default)
        override fun contains(key: String?) = key in values
        override fun edit() = this
        override fun registerOnSharedPreferenceChangeListener(it: OnSharedPreferenceChangeListener?) = Unit
        override fun unregisterOnSharedPreferenceChangeListener(it: OnSharedPreferenceChangeListener?) = Unit
        override fun putString(key: String?, value: String?) = put(key, value)
        override fun putStringSet(key: String?, value: Set<String>?) = put(key, value)
        override fun putInt(key: String?, value: Int) = put(key, value)
        override fun putLong(key: String?, value: Long) = put(key, value)
        override fun putFloat(key: String?, value: Float) = put(key, value)
        override fun putBoolean(key: String?, value: Boolean) = put(key, value)
        override fun remove(key: String?) = apply { values -= key!! }
        override fun clear() = apply { values.clear() }
        override fun commit() = true
        override fun apply() = Unit
    }
}
