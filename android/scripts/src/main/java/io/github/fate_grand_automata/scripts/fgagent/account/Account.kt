package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.ServantLevels
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.JsonTransformingSerializer

/**
 * A servant of the account. Somebody with several cards counts once, with the best of them.
 *
 * @param number the collection number
 * @param skills a skill that isn't unlocked yet counts as level 1, and is in [lockedSkills], from 1
 * @param appends levels of the five append skills, 0 = not unlocked yet
 * @param details `null` if nobody has opened them yet
 * @param others the other cards that were raised as well, the highest level first. Only if the user has asked for them
 * @param unread which of these were never read, because this build leaves them out. They are as if nothing was unlocked or raised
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
    val details: ServantDetails? = null,
    val others: List<OwnedServant> = emptyList(),
    val unread: Set<AccountValue> = emptySet(),
)

/**
 * What only the details of a servant show, and no list.
 *
 * @param fouHp and [fouAtk] what Fous have added, up to 2,000
 * @param skillUpgrades how many Rank Up quests have upgraded each of the three skills
 * @param npUpgrades the same for the Noble Phantasm
 * @param codes collection numbers of the command codes on the five cards, 0 = none. Empty if they could not be read
 * @param unread like that of [OwnedServant]
 */
@Serializable
data class ServantDetails(
    val fouHp: Int = 0,
    val fouAtk: Int = 0,
    val skillUpgrades: List<Int> = List(3) { 0 },
    val npUpgrades: Int = 0,
    val codes: List<Int> = emptyList(),
    val unread: Set<AccountValue> = emptySet(),
) {
    companion object {
        /** Of [fouHp] and of [fouAtk] */
        const val MOST_FOUS = 2000
    }
}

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
enum class AccountPart { Servants, CraftEssences, Items, MysticCodes }

/** Also takes an object with the level of each */
internal object MysticCodeKeys : JsonTransformingSerializer<List<String>>(ListSerializer(String.serializer())) {
    override fun transformDeserialize(element: JsonElement) =
        if (element is JsonObject) JsonArray(element.keys.map(::JsonPrimitive)) else element
}

/**
 * What the player has, as it was read from the game.
 *
 * @param mysticCodes keys of those that the model knows. The roster of FGAgent has the same field, and it may have their levels too
 * @param partyLimit how much a party may cost. It grows with the level of the Master
 * @param storyParty the own servants who were put into the party of the game last, two for the front line first
 * @param ownParties the parties of the game as they were seen last, by their number
 * @param isPartyOutdated whether a servant is new or stronger since then, so that the party only stays if hardly another one is better
 * @param raised whom the app has raised, and who has not been in the front line of [storyParty] since
 * @param newest collection numbers of the newest cards, to know the next time which ones came after them
 * @param opened servants whose details were read by a reading that has not come to its end. The next one goes on after them
 * @param readAt when each part was read, in seconds since 1970
 * @param unclear what could not be read for certain, for the user to look at
 * @param doneChapters where no free quest with a reward is left: the name of the chapter -> what the number on it looks like, see
 * [NumberLook]
 * @param server on which it is, as [GameServer.simple] has it. `null` if it was read before there was more than the Korean one
 * @param answers what the user said about such cards: which number they look like -> which one they are
 */
@Serializable
data class Account(
    val servants: List<OwnedServant> = emptyList(),
    val craftEssences: List<OwnedCraftEssence> = emptyList(),
    val items: List<OwnedItem> = emptyList(),
    val qp: Long? = null,
    val materials: OwnedMaterials = OwnedMaterials(),
    @SerialName("mystic_codes")
    @Serializable(with = MysticCodeKeys::class)
    val mysticCodes: List<String> = emptyList(),
    val partyLimit: Int? = null,
    val storyParty: List<PartyMember> = emptyList(),
    val ownParties: Map<Int, SeenParty> = emptyMap(),
    val isPartyOutdated: Boolean = false,
    val raised: Set<Int> = emptySet(),
    val newest: List<Int> = emptyList(),
    val opened: List<Int> = emptyList(),
    val readAt: Map<AccountPart, Long> = emptyMap(),
    val unclear: List<UnclearCard> = emptyList(),
    val answers: Map<AccountPart, Map<Int, Int>> = emptyMap(),
    val doneChapters: Map<String, String> = emptyMap(),
    val server: String? = null,
) {
    /** Whether it can be the one in the game of this [server]. One of which nothing was read yet can be any. */
    fun isOn(server: GameServer) = when {
        this.server != null -> this.server == server.simple
        readAt.isEmpty() && servants.isEmpty() -> true
        else -> server is GameServer.Kr
    }

    /** Whether it is enough to read what changed. Not if the app before this one did not read all of the [values]. */
    fun isComplete(values: Set<AccountValue> = AccountValue.ALL) =
        AccountPart.Servants in readAt && servants.none { servant -> servant.unread.any { it in values } }

    /** What a battle needs to know about an own servant, `null` if the account doesn't have it */
    fun levels(servant: Int) = servants.firstOrNull { it.number == servant }?.let {
        val appends = it.appends.takeIf { _ -> AccountValue.AppendSkills !in it.unread }.orEmpty()

        ServantLevels(
            it.skills,
            it.np,
            append2 = appends.getOrNull(1),
            append5 = appends.getOrNull(4),
            codes = it.details?.takeIf { sheet -> AccountValue.CommandCodes !in sheet.unread }?.codes,
            rankUps = it.details?.takeIf { sheet -> AccountValue.RankUps !in sheet.unread }
                ?.let { sheet -> sheet.skillUpgrades + sheet.npUpgrades },
        )
    }

    /** Whether there is a servant who is new, or has something higher than [before] */
    fun isStrongerThan(before: Account): Boolean {
        val known = before.servants.associateBy { it.number }

        return servants.any { new ->
            val old = known[new.number] ?: return@any true

            new.level > old.level || new.np > old.np || new.lockedSkills.size < old.lockedSkills.size ||
                new.skills.zip(old.skills).any { (now, then) -> now > then } ||
                new.appends.zip(old.appends).any { (now, then) -> now > then } ||
                new.details.isStrongerThan(old.details)
        }
    }

    /** Only if both were read: to know more than before doesn't make anybody stronger. */
    private fun ServantDetails?.isStrongerThan(before: ServantDetails?): Boolean {
        if (this == null || before == null) return false
        if (fouHp > before.fouHp || fouAtk > before.fouAtk) return true
        if (AccountValue.RankUps in unread + before.unread) return false

        return npUpgrades > before.npUpgrades ||
            skillUpgrades.zip(before.skillUpgrades).any { (now, then) -> now > then }
    }

    /** After [members] were found in a party of the game, or put there. If they are who was there before, nobody new had a chance yet. */
    fun withStoryParty(number: Int, members: List<PartyMember>) = copy(
        storyParty = members,
        isPartyOutdated = isPartyOutdated && members == storyParty,
        raised = raised - members.take(OWN_FRONT).map { it.servant }.toSet(),
        ownParties = ownParties + (number to SeenParty.put(members)),
    )

    fun toJson() = json.encodeToString(serializer(), this)

    companion object {
        private val json = Json { ignoreUnknownKeys = true }

        /** The third one in the front line is the friend. */
        private const val OWN_FRONT = 2

        /** @throws IllegalArgumentException if this isn't an account */
        fun parse(text: String) = json.decodeFromString(serializer(), text)
    }
}
