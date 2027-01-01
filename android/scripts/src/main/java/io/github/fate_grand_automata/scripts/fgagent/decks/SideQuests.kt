package io.github.fate_grand_automata.scripts.fgagent.decks

import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * A quest outside the main story.
 *
 * @param name as the game writes it. Several can have the same one
 * @param level the one that the game recommends
 * @param className of a training ground, in small letters
 * @param phases how many battles it takes to clear it
 * @param battles those of them whose enemies are known, in order
 */
@Serializable
class SideQuest(
    val name: String,
    val kind: Kind,
    val level: Int,
    val className: String? = null,
    val phases: Int = 1,
    val battles: List<DeckStoryBattle>,
) {
    /** The last three are the daily quests of the Chaldea Gate. */
    enum class Kind { Free, Interlude, RankUp, Embers, Training, Qp }

    /** @param phase from 1. `null` if it isn't clear which one comes */
    fun battles(phase: Int?) = battles.filter { it.key.endsWith("/$phase") }.ifEmpty { battles }
}

/**
 * The battles outside the main story, with all that their enemies can do to a party. `python -m harness.port_decks assets` in
 * FGAgent makes the file.
 */
@Serializable
class SideQuests(val quests: List<SideQuest>, private val enemies: List<DeckEnemy>) {
    fun quest(battle: DeckStoryBattle) =
        DeckQuest(battle.key, battle.field, battle.waves.map { wave -> wave.map { enemies[it] } })

    /** Those of a quest that is chosen by what is known about it */
    fun battles(quest: FarmQuest) = when (quest) {
        is FarmQuest.Free -> quests.flatMap { it.battles }.filter { it.key.startsWith("${quest.quest.id}/") }

        is FarmQuest.Daily -> quests.filter {
            it.kind.name == quest.kind.name && it.className == quest.className && it.level == quest.level
        }.flatMap { it.battles }
    }

    /** @param names what they are called on another server than the Korean one, by the number of the quest */
    fun named(names: Map<Int, String>) = SideQuests(
        quests.map { quest ->
            val number = quest.battles.firstOrNull()?.key?.substringBefore('/')?.toInt()
            val name = names[number] ?: return@map quest

            SideQuest(name, quest.kind, quest.level, quest.className, quest.phases, quest.battles)
        },
        enemies,
    )

    companion object {
        /** @throws IllegalArgumentException if it is something else */
        fun parse(text: String) = Json.decodeFromString<SideQuests>(text)
    }
}
