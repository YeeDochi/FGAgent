package io.github.fate_grand_automata.util

import android.content.ContextWrapper
import android.content.SharedPreferences
import android.content.SharedPreferences.OnSharedPreferenceChangeListener
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefMaker
import io.github.fate_grand_automata.prefs.core.PrefsCore

/** The settings of Android without Android */
internal class MemorySettings :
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

/** The settings of the app as they are after it was installed */
internal fun newPrefs(accounts: AccountBook) = PrefsCore(PrefMaker(MemorySettings()), accounts, ContextWrapper(null))
