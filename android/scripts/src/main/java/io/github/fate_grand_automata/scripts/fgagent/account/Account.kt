package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ServantLevels
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * A servant of the account. Somebody with several cards counts once, with the best of them.
 *
 * @param number the collection number
 * @param skills a skill that isn't unlocked yet counts as level 1, and is in [lockedSkills], from 1
 * @param appends levels of the five append skills, 0 = not unlocked yet
 */
@Serializable
data class OwnedServant(
    val number: Int,
    val level: Int = 1,
    val maxLevel: Int = 1,
    val np: Int = 1,
    val skills: List<Int> = List(3) { 1 },
    val lockedSkills: List<Int> = emptyList(),
    val appends: List<Int> = List(5) { 0 },
    val cards: Int = 1,
)

/**
 * All copies of a Craft Essence.
 *
 * @param limitBreaks and [level] of the best copy
 * @param fullCopies how many of them have all four limit breaks
 */
@Serializable
data class OwnedCraftEssence(
    val number: Int,
    val copies: Int,
    val limitBreaks: Int,
    val level: Int,
    val fullCopies: Int,
)

/** @param key its file, or empty if there is no picture of it */
@Serializable
data class OwnedItem(val key: String, val count: Int)

/** Embers, Fous and so on, with the names that FGAgent has for them, and how many cards there are */
@Serializable
data class OwnedMaterials(
    val embers: Map<String, Int> = emptyMap(),
    val fous: Map<String, Int> = emptyMap(),
    val npUp: Map<Int, Int> = emptyMap(),
    val ceExp: Map<String, Int> = emptyMap(),
)

/** What can be read on its own */
enum class AccountPart { Servants, CraftEssences, Items }

/**
 * What the player has, as it was read from the game.
 *
 * @param partyLimit how much a party may cost. It grows with the level of the Master
 * @param storyParty the own servants of the last story battle, two for the front line first
 * @param newest collection numbers of the newest cards, to know the next time which ones came after them
 * @param readAt when each part was read, in seconds since 1970
 */
@Serializable
data class Account(
    val servants: List<OwnedServant> = emptyList(),
    val craftEssences: List<OwnedCraftEssence> = emptyList(),
    val items: List<OwnedItem> = emptyList(),
    val qp: Int? = null,
    val materials: OwnedMaterials = OwnedMaterials(),
    val partyLimit: Int? = null,
    val storyParty: List<PartyMember> = emptyList(),
    val newest: List<Int> = emptyList(),
    val readAt: Map<AccountPart, Long> = emptyMap(),
) {
    /** Only then is it enough to read what changed. */
    val isComplete get() = AccountPart.Servants in readAt

    /** What the party screen shows of an own servant, `null` if the account doesn't have it */
    fun levels(servant: Int) = servants.firstOrNull { it.number == servant }?.let { ServantLevels(it.skills, it.np) }

    fun toJson() = json.encodeToString(serializer(), this)

    companion object {
        private val json = Json { ignoreUnknownKeys = true }

        /** @throws IllegalArgumentException if this isn't an account */
        fun parse(text: String) = json.decodeFromString(serializer(), text)
    }
}
