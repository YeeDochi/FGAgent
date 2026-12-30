package io.github.fate_grand_automata.ui.laplace

import android.content.Context
import android.provider.Settings
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.SupportImageKind
import io.github.fate_grand_automata.accessibility.isFgaOn
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.enums.MaterialEnum
import io.github.fate_grand_automata.scripts.enums.SupportSelectionModeEnum
import io.github.fate_grand_automata.scripts.prefs.IBattleConfig
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.ISupportPreferences
import io.github.fate_grand_automata.util.drawable
import io.github.fate_grand_automata.util.simpleStringRes
import io.github.fate_grand_automata.util.stringRes
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import javax.inject.Inject
import javax.inject.Singleton

/** A battle script in our list. FGA has its own list, and the editor that ours opens too. */
data class ListedScript(
    val id: String,
    val name: String,
    val notes: String,
    val server: GameServer?,
    val materials: List<MaterialEnum>,
    /** Laplace ends the run there */
    val usesCommandSpell: Boolean,
) {
    /** The first line of the notes that says something */
    val note get() = notes.lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() }.orEmpty()

    companion object {
        /** In the same order as FGA's list */
        val ORDER = compareBy<ListedScript, Int?>(nullsFirst()) { script ->
            script.server?.let { GameServers.values.indexOf(it) }
        }.thenBy(String.CASE_INSENSITIVE_ORDER) { it.name }

        /** @return `null` for a new one without a name. The editor deletes it if it doesn't get one. */
        fun of(script: IBattleConfig): ListedScript? {
            val saved = script.export()
            if (saved.isEmpty()) return null

            return ListedScript(
                id = script.id,
                name = script.name,
                notes = (saved["autoskill_notes"] as? String).orEmpty(),
                server = script.server,
                materials = script.materials.toList(),
                usesCommandSpell = FgaFolder.usesCommandSpell(script.skillCommand),
            )
        }

        /** The pictures that a script looks for in the list of supports, but that aren't there: "서번트 Merlin" */
        fun missingPictures(support: ISupportPreferences, here: Map<SupportImageKind, Set<String>>): List<String> {
            if (SupportSelectionModeEnum.Preferred !in listOf(support.selectionMode, support.fallbackTo)) {
                return emptyList()
            }

            return SupportImageKind.entries.flatMap { kind ->
                val (label, names) = when (kind) {
                    SupportImageKind.Servant -> "서번트" to support.preferredServants
                    SupportImageKind.CE -> "예장" to support.preferredCEs
                    SupportImageKind.Friend -> "친구" to if (support.friendsOnly) support.friendNames else emptyList()
                }
                (names.toSet() - here[kind].orEmpty()).map { "$label ${it.removeSuffix(".png")}" }
            }
        }
    }
}

/** What the tab for FGA shows: its battle scripts, and how it goes with those of another FGA. */
@Singleton
class FgaScripts @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val prefs: IPreferences,
    val import: FgaImport,
) {
    /** The one that was opened last, so that the list can show it again */
    @Volatile
    private var opened: String? = null

    fun has(id: String) = prefs.battleConfigs.any { it.id == id }

    fun onOpen(id: String) {
        opened = id
    }

    /** @param isBrief only what tells whether something is new, for asking again and again */
    fun toJson(isBrief: Boolean): JsonObject {
        val all = prefs.battleConfigs
        val scripts = all.mapNotNull(ListedScript::of).sortedWith(ListedScript.ORDER)

        return buildJsonObject {
            import.toJson().forEach { (name, value) -> put(name, value) }
            put("fgaOn", isFgaOn())
            put("mark", scripts.hashCode())
            if (!isBrief) {
                val pictures = import.supportPictures()
                val support = all.associate { it.id to it.support }
                // Of no use to a player with only one server
                val showsServer = scripts.distinctBy { it.server }.size > 1

                put("opened", opened)
                putJsonArray("scripts") {
                    scripts.forEach { script ->
                        val missing = pictures?.let { ListedScript.missingPictures(support.getValue(script.id), it) }
                        add(toJson(script, showsServer, missing.orEmpty()))
                    }
                }
            }
        }
    }

    private fun toJson(script: ListedScript, showsServer: Boolean, missing: List<String>): JsonElement =
        buildJsonObject {
            put("id", script.id)
            put("name", script.name)
            put("note", script.note)
            put("notes", script.notes)
            put("server", script.server?.takeIf { showsServer }?.let { context.getString(it.simpleStringRes) })
            put("missing", missing.joinToString(", "))
            put("spell", script.usesCommandSpell)
            putJsonArray("materials") {
                script.materials.take(MATERIALS).forEach {
                    addJsonObject {
                        put("key", it.name)
                        put("name", context.getString(it.stringRes))
                    }
                }
            }
        }

    private fun isFgaOn() = isFgaOn(
        Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES),
        context.packageName,
    )

    /** @return `null` if FGA has no such material */
    fun material(name: String): ByteArray? = MaterialEnum.entries.find { it.name == name }?.let { material ->
        context.resources.openRawResource(material.drawable).use { it.readBytes() }
    }

    private companion object {
        /** As many as in FGA's list */
        const val MATERIALS = 3
    }
}
