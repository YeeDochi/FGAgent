package io.github.fate_grand_automata.prefs.core

import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull
import java.io.File
import java.io.IOException
import kotlin.properties.ReadWriteProperty
import kotlin.reflect.KProperty

/** An account of the game that the app knows. The number is also the name of its folder, so that a new name moves nothing. */
@Serializable
data class SavedAccount(val id: Int, val name: String)

/**
 * The accounts, of which one is chosen. Everything that is saved about it is in its [folder]:
 * ```
 * accounts.json              which one is chosen, and all with their names
 * accounts/1/account.json    and last_party.json, unclear/
 * accounts/1/settings.json   what it may spend
 * ```
 * Before there were several, all of it was right in [files] and in the settings of the app. That becomes the first account. The
 * old files stay until the next version of the app.
 *
 * @param oldSettings the settings of the app, from which the first account gets its own
 */
class AccountBook(private val files: File, private val oldSettings: () -> Map<String, *>) {
    @Serializable
    private data class Saved(val chosen: Int, val accounts: List<SavedAccount>)

    private val list = File(files, "accounts.json")
    private val folders = File(files, "accounts")

    private var saved: Saved
    private var settings: JsonObject? = null

    /** What went wrong when the first account got its folder. It is still at its old place then, and next time that is tried again. */
    val problem: IOException?

    init {
        val known = read()
        saved = known ?: Saved(1, listOf(SavedAccount(1, "${NAME}1")))
        problem = if (known != null) {
            null
        } else {
            try {
                move()
                write(saved)
                null
            } catch (e: IOException) {
                e
            }
        }
    }

    val chosen @Synchronized get() = saved.accounts.first { it.id == saved.chosen }
    val accounts @Synchronized get() = saved.accounts

    /** Where the files of the chosen account are */
    val folder get() = folder(chosen.id)

    fun folder(id: Int) = if (problem != null) files else File(folders, "$id").apply { mkdirs() }

    @Synchronized
    fun choose(id: Int) {
        if (saved.accounts.none { it.id == id } || id == saved.chosen) return
        change(saved.copy(chosen = id))
    }

    /** The new one is chosen, and may not spend anything yet. */
    @Synchronized
    fun add(name: String): SavedAccount {
        val account = new(name, saved.accounts)
        change(Saved(account.id, saved.accounts + account))

        return account
    }

    @Synchronized
    fun rename(id: Int, name: String) {
        val others = saved.accounts.filter { it.id != id }
        change(
            saved.copy(
                accounts = saved.accounts.map {
                    if (it.id ==
                        id
                    ) {
                        it.copy(name = nameOf(name, others))
                    } else {
                        it
                    }
                },
            ),
        )
    }

    /** There is always one, so an empty one comes after the last. */
    @Synchronized
    fun delete(id: Int) {
        if (saved.accounts.none { it.id == id }) return
        val left = saved.accounts.filter { it.id != id }.ifEmpty { listOf(new("", emptyList())) }
        change(Saved(saved.chosen.takeIf { it != id } ?: left.first().id, left))
        // Only now, so that no account is in the list without its files
        File(folders, "$id").deleteRecursively()
    }

    private fun new(name: String, others: List<SavedAccount>): SavedAccount {
        problem?.let { throw IOException("The first account could not get its folder", it) }

        // Never the folder of another one, also not if that is only a leftover
        return SavedAccount((numbers() + others.map { it.id }).maxOrNull().let { (it ?: 0) + 1 }, nameOf(name, others))
    }

    private fun nameOf(name: String, others: List<SavedAccount>) =
        name.trim().replace(SPACES, " ").take(MAX_NAME).trim().ifEmpty {
            generateSequence(1) { it + 1 }.map { "$NAME$it" }.first { free -> others.none { it.name == free } }
        }

    private fun numbers() = folders.listFiles()?.mapNotNull { it.name.toIntOrNull() }.orEmpty().sorted()

    private fun change(new: Saved) {
        problem?.let { throw IOException("The first account could not get its folder", it) }
        write(new)
        saved = new
        settings = null
    }

    private fun write(new: Saved) = list.replaceWith(Json.encodeToString(Saved.serializer(), new))

    /** `null` if there was never more than one account. */
    private fun read(): Saved? {
        val known = try {
            list.takeIf { it.isFile }?.let { Json.decodeFromString(Saved.serializer(), it.readText()) }
                ?.takeIf { saved -> saved.accounts.any { it.id == saved.chosen } }
        } catch (_: IllegalArgumentException) {
            null
        }

        // A broken list must not cost an account. Without a list, a single folder is one that was not finished
        return known ?: numbers().takeIf { (list.isFile && it.isNotEmpty()) || it.size > 1 }?.let { ids ->
            Saved(ids.first(), ids.mapIndexed { i, id -> SavedAccount(id, "$NAME${i + 1}") }).also(::write)
        }
    }

    /** Copies what there is to the folder of the first account, and looks whether all of it has arrived. */
    private fun move() {
        val new = File(folders, "1")
        if (!new.deleteRecursively() || !new.mkdirs()) throw IOException("Can't make $new")
        for (name in MOVED) {
            val from = File(files, name)
            if (!from.exists()) continue
            val to = File(new, name)
            from.copyRecursively(to)
            if (!to.isSameAs(from)) throw IOException("$name did not arrive as it was")
        }
        // These are there only if this went wrong before
        val own = File(files, SETTINGS).takeIf { it.isFile }?.let(::parse) ?: oldSettings().toSettings()
        File(new, SETTINGS).replaceWith(own.toString())
        if (parse(File(new, SETTINGS)) != own) throw IOException("The settings did not arrive as they were")
    }

    private fun File.isSameAs(other: File): Boolean = if (other.isDirectory) {
        list().orEmpty().toSet() == other.list().orEmpty().toSet() &&
            other.listFiles().orEmpty().all { File(this, it.name).isSameAs(it) }
    } else {
        isFile && readBytes().contentEquals(other.readBytes())
    }

    // -- settings ---------------------------------------------------------------------------------

    /** One of the [KEYS] */
    fun int(key: String, default: Int = 0) = setting(key, default) { it.intOrNull }

    fun bool(key: String, default: Boolean = false) = setting(key, default) { it.booleanOrNull }

    private fun <T : Any> setting(key: String, default: T, read: (JsonPrimitive) -> T?): AccountPref<T> {
        require(key in KEYS)

        return object : AccountPref<T> {
            override fun get() = (settings()[key] as? JsonPrimitive)?.let(read) ?: default

            override fun set(value: T) =
                change(key, if (value is Int) JsonPrimitive(value) else JsonPrimitive(value as Boolean))
        }
    }

    @Synchronized
    private fun settings() = settings
        ?: (
            parse(File(folder, SETTINGS)) ?: if (problem !=
                null
            ) {
                oldSettings().toSettings()
            } else {
                JsonObject(emptyMap())
            }
            )
            .also { settings = it }

    @Synchronized
    private fun change(key: String, value: JsonPrimitive) {
        val new = JsonObject(settings() + (key to value))
        File(folder, SETTINGS).replaceWith(new.toString())
        settings = new
    }

    /** `null` if it can't be read. Nothing may be spent then. */
    private fun parse(file: File) = try {
        file.takeIf { it.isFile }?.let { Json.parseToJsonElement(it.readText()) as? JsonObject }
    } catch (_: SerializationException) {
        null
    }

    private fun Map<String, *>.toSettings() = JsonObject(
        KEYS.mapNotNull { key ->
            when (val value = this[key]) {
                is Int -> key to JsonPrimitive(value)
                is Boolean -> key to JsonPrimitive(value)
                else -> null
            }
        }.toMap(),
    )

    companion object {
        const val MAX_NAME = 20
        private const val NAME = "계정 "
        private const val SETTINGS = "settings.json"
        private val MOVED = listOf("account.json", "last_party.json", "unclear")
        private val SPACES = Regex("\\s+")

        /** Runs that go into battle with a party of the game that the player picks */
        val PARTY_MODES = listOf(
            ScriptModeEnum.AiStory,
            ScriptModeEnum.AiFreeQuests,
            ScriptModeEnum.AiInterludes,
            ScriptModeEnum.AiDaily,
            ScriptModeEnum.AiBattle,
            ScriptModeEnum.AiRaise,
        )

        fun partyKey(mode: ScriptModeEnum) = "party_${mode.name.lowercase()}"

        /** What every account has for itself: what may be spent, the party that may be changed, and those that go into battle */
        val KEYS =
            listOf("recommended_party", "story_raises", "story_materials", "story_summons", "story_quartz_summons") +
                listOf("story_revivals", "story_last_chapter") +
                listOf("story_apples", "free_quest_apples").flatMap { key ->
                    listOf("copper", "bronze", "silver", "gold").map { "${key}_$it" }
                } +
                PARTY_MODES.map(::partyKey)

        /** Nobody may see half of it, also not if the app ends right now. */
        private fun File.replaceWith(text: String) {
            val part = File(path + ".part")
            part.writeText(text)
            if (!part.renameTo(this)) {
                // Not every system replaces a file
                part.copyTo(this, overwrite = true)
                part.delete()
            }
        }
    }
}

/** A setting of the chosen account. It changes with the account. */
interface AccountPref<T> : ReadWriteProperty<Any, T> {
    fun get(): T
    fun set(value: T)

    override fun getValue(thisRef: Any, property: KProperty<*>) = get()
    override fun setValue(thisRef: Any, property: KProperty<*>, value: T) = set(value)
}
