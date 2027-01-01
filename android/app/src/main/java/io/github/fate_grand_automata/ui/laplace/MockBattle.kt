package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.ai.sheba.DECK_SIZE
import io.github.fate_grand_automata.scripts.ai.sheba.Deck
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.DeckPlan
import io.github.fate_grand_automata.scripts.ai.sheba.DeckPlanner
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRoster
import io.github.fate_grand_automata.scripts.ai.sheba.DeckSheba
import io.github.fate_grand_automata.scripts.ai.sheba.DeckUpgrade
import io.github.fate_grand_automata.scripts.ai.sheba.FRONT_SIZE
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdvice
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthPlanner
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthTrismegistus
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.party.AiParty
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyException
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.PartyProblem
import io.github.fate_grand_automata.scripts.fgagent.party.PartyRequest
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.RunLog
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import timber.log.Timber
import javax.inject.Inject
import javax.inject.Singleton

/**
 * The tab for parties: whom to take to a battle, and whom to raise first. No battle is played for it:
 * the party model says what it expects, and `estimate` tells the pages so.
 */
@Singleton
class MockBattle @Inject constructor(
    private val files: AndroidAiFiles,
    private val accounts: AndroidAccountFiles,
    private val prefs: PrefsCore,
    data: GameData,
) : PartyRequest {
    private class Result(val quest: String, val plan: JsonObject, val deck: Deck, val changes: Int)

    /** The last one, so that it is still there after a look at another tab. It is only right for the account as it was then. */
    private var last: Result? = null
        get() = field?.takeIf { it.changes == accounts.changes }

    private val costs by data.made(accounts::isJapanese) { PartyCosts(accounts.catalog) }

    /** The quest whose party the user wants to have in the game */
    private var asked = ""
        get() = field.takeIf { askedFor == accounts.chosen.id }.orEmpty()
        set(value) {
            field = value
            askedFor = accounts.chosen.id
        }
    private var askedFor = 0

    /** The quest whose party was put there last, and how that went */
    private var ended: Pair<String, String>? = null
        get() = field?.takeIf { endedFor == accounts.chosen.id }
        set(value) {
            field = value
            endedFor = accounts.chosen.id
        }
    private var endedFor = 0

    /** Whether a party is being put into the game right now */
    @Volatile
    var isPutting = false

    /** @param isServiceOn whether the button is over the game */
    @Synchronized
    fun state(isServiceOn: Boolean) = buildJsonObject {
        putJsonArray("quests") {
            for (boss in files.deckBook.bosses) {
                addJsonObject {
                    put("key", boss.key)
                    put("title", boss.title)
                    put("chapter", boss.chapter)
                    putJsonArray("classes") { boss.classes.forEach { add(JsonPrimitive(it)) } }
                    put("notes", boss.notes)
                    put("left_out", boss.leftOut)
                    put("order_change", boss.orderChange)
                }
            }
        }
        put("estimate", true)
        put("running", false)
        put("quest", last?.quest.orEmpty())
        put("result", last?.plan ?: JsonNull)
        putJsonObject("put") {
            put("party", number)
            put("running", isPutting)
            put("asked", isAsked)
            put(
                "status",
                when {
                    isPutting -> RunLog.lines.lastOrNull {
                        AiParty.MARK in it
                    }?.substringAfter(AiParty.MARK)?.trim().orEmpty()

                    isAsked -> (if (isServiceOn) "" else "‘내 계정’에서 라플라스를 시작한 뒤, ") +
                        "게임에서 터미널을 열고 ▶를 누르세요. ‘파티 넣기’가 골라져 있습니다"

                    else -> ended?.takeIf { it.first == last?.quest }?.second.orEmpty()
                },
            )
        }
    }

    // -- into the game ----------------------------------------------------------------------------

    /** Whether the user has asked for a party on the pages of the app */
    val isAsked get() = asked.isNotEmpty()

    /** Those that would go into the game now. Empty if no party was recommended yet */
    val names get() = last?.deck?.goingAlong?.map {
        accounts.catalog.servants[it.servant]?.name ?: "No.${it.servant}"
    }.orEmpty()

    override val number get() = prefs.recommendedParty.get()

    /** The button over the game does it, because it needs the screen. */
    @Synchronized
    fun ask() {
        asked = last?.quest ?: throw LaplaceException("먼저 파티를 추천받으세요")
        ended = null
    }

    @Synchronized
    override fun members(limit: Int): List<PartyMember>? {
        val quest = asked.ifEmpty { last?.quest } ?: return null
        accounts.setPartyLimit(limit)
        val deck =
            last?.takeIf { it.quest == quest && partyLimit(limit).fits(it.deck.members, it.deck.ces) }?.deck ?: try {
                plan(quest)
                last?.deck
            } catch (e: IllegalArgumentException) {
                Timber.w(e)
                throw PartyException(PartyProblem.TooExpensive)
            }

        return deck?.goingAlong
    }

    /** @param message what the user is told */
    @Synchronized
    fun ended(isDone: Boolean, message: String) {
        ended = asked.ifEmpty { last?.quest.orEmpty() } to message
        if (isDone) asked = ""
    }

    /** The last place of the reserve is for the support. */
    private val Deck.goingAlong
        get() = members.zip(ces).take(DECK_SIZE - 1).map { (servant, ce) ->
            PartyMember(servant.number, servant.growth.level, ce?.number, ce?.full == true)
        }

    private fun partyLimit(limit: Int) = DeckLimit(limit) { servant, ce -> costs.of(servant.number, ce?.number) }

    // -- the recommendation -----------------------------------------------------------------------

    /** Every battle of the main story */
    fun battles() = buildJsonObject {
        putJsonArray("wars") {
            for (war in files.deckStories.wars) {
                addJsonObject {
                    put("id", war.id)
                    put("name", war.name)
                    putJsonArray("battles") {
                        for (battle in war.battles) {
                            addJsonObject {
                                put("key", battle.key)
                                put("title", battle.title)
                                put("level", battle.level)
                                put("guest", battle.guest)
                                put("restricted", battle.restricted)
                            }
                        }
                    }
                }
            }
        }
    }

    @Synchronized
    fun plan(key: String) {
        val quest = quest(key) ?: throw LaplaceException("모의전을 할 수 없는 퀘스트입니다")
        val changes = accounts.changes
        val account = accounts.account()
        val roster = DeckRoster.of(account, files.deckBook)
        if (roster.servants.isEmpty()) throw LaplaceException("먼저 ‘내 계정’에서 계정을 읽어 주세요")
        val limit = account.partyLimit?.let(::partyLimit)
        val (plan, advice) = files.openDeckNet().use { net ->
            val plan = DeckPlanner(files.deckBook, net).plan(roster, quest, limit)

            plan to
                files.openGrowthNet().use {
                    GrowthPlanner(files.deckBook, files.growthCosts, net, it).advise(account, quest, limit = limit)
                }
        }

        last = Result(key, plan.toJson(key, roster, account.partyLimit, advice), plan.deck, changes)
    }

    /**
     * This page only knows the models of now. If another [format][io.github.fate_grand_automata.scripts.ai.ModelFormat] is
     * chosen, those of the app answer instead.
     *
     * @return whose place they take
     */
    private fun standIns() = mapOf(DeckSheba.Format to "시바", GrowthTrismegistus.Format to "트리스메기스투스")
        .filterKeys { files.formatOf(it.kind) != it }.values

    private fun quest(key: String): DeckQuest? = files.deckBook.bosses.find { it.key == key }?.quest
        ?: files.deckStories.run { battle(key)?.let(::quest) }

    private fun DeckPlan.toJson(key: String, roster: DeckRoster, limit: Int?, advice: GrowthAdvice) = buildJsonObject {
        put("decision", if (isReady) "FIGHT" else "FARM_AND_LEVEL")
        put("estimate", true)
        putJsonArray("stand_ins") { standIns().forEach { add(JsonPrimitive(it)) } }
        put("quest", key)
        put(if (isReady) "win_rate" else "current_win_rate", forecast.win)
        put("unknown", roster.unknown.size)
        put("cost", costs.of(deck.goingAlong))
        put("max_cost", limit)
        putJsonArray("best_party") {
            deck.members.forEachIndexed { i, servant ->
                addJsonObject {
                    putServant(servant)
                    put("level", servant.growth.level)
                    put("np_level", servant.growth.np)
                    putNumbers("skill_levels", servant.growth.skills)
                    putNumbers("locked_skills", servant.growth.lockedSkills)
                    put("position", if (i < FRONT_SIZE) "front" else "reserve")
                    deck.ces[i]?.let { ce -> putJsonObject("ce") { putCe(ce) } }
                }
            }
        }
        putJsonObject("next_step") {
            put("action", advice.action.key)
            advice.servant?.let { putLabel(accounts.catalog.servants[it], it) }
            put("level", advice.level)
            put("ascend", advice.isAscension)
            put("gain", advice.gain)
        }
        putJsonArray("upgrade_plan") { upgrades.forEach { addJsonObject { putUpgrade(it, forecast.win) } } }
    }

    private fun JsonObjectBuilder.putUpgrade(up: DeckUpgrade, now: Float) {
        val (from, to) = up.before.growth to up.after.growth

        putServant(up.before)
        put("from_level", from.level)
        put("to_level", to.level)
        putNumbers("from_skill_levels", from.skills)
        putNumbers("to_skill_levels", to.skills)
        put("from_append2", from.append2)
        put("to_append2", to.append2)
        put("grails", up.grails)
        put("class_advantage", up.countersBoss)
        put("in_party", up.isInParty)
        put("projected_win_rate", up.forecast.win)
        put("delta_win_rate", up.forecast.win - now)
    }

    private fun JsonObjectBuilder.putServant(servant: DeckServant) {
        putLabel(accounts.catalog.servants[servant.number], servant.number)
        put("class_name", servant.className)
    }

    private fun JsonObjectBuilder.putCe(ce: DeckCeKey) {
        putLabel(accounts.catalog.craftEssences[ce.number], ce.number)
        put("mlb", ce.full)
    }

    private fun JsonObjectBuilder.putLabel(card: CardInfo?, number: Int) {
        put("label", card?.name ?: "No.$number")
        put("rarity", card?.rarity)
        put("face", card?.face)
    }
}
