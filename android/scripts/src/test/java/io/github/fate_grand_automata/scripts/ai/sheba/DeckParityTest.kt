package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckRankUps
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStories
import io.github.fate_grand_automata.scripts.fgagent.decks.SideQuests
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * The parties, numbers and scores that `python -m harness.port_decks samples` in FGAgent got. Run it again if this fails
 * after a change there.
 */
class DeckParityTest {
    @Serializable
    private class Member(
        val number: Int,
        val level: Int,
        val np: Int,
        val skills: List<Int>,
        val append2: Int,
        val append5: Int,
        val append3: Int,
        val append4: Int,
        val locked: List<Int>,
        /** ATK and HP */
        val fous: List<Int>,
        val upgrades: RankUps?,
    ) {
        fun servant() = checkNotNull(
            Decks.book.servant(
                number,
                DeckGrowth(
                    level,
                    np,
                    skills,
                    locked,
                    append2,
                    append5,
                    fouAtk = fous[0],
                    fouHp = fous[1],
                    rankUps = upgrades?.let { DeckRankUps(it.skills, it.np) },
                    append3 = append3,
                    append4 = append4,
                ),
            ),
        )
    }

    /** `null` = not read */
    @Serializable
    private class RankUps(val skills: List<Int>, val np: Int)

    @Serializable
    private class Party(
        val boss: String,
        val members: List<Member>,
        val ces: List<JsonElement>,
        val features: List<Double>,
        val forecast: List<Float>,
    )

    @Serializable
    private class Score(
        val boss: String,
        val members: List<Member>,
        val attack: List<Double>,
        val support: List<Double>,
    )

    @Serializable
    private class Seed(val members: List<Int>, val ces: List<JsonElement>)

    @Serializable
    private class Raised(val number: Int, val level: Int, val action: String, val grails: Int, val counters: Boolean)

    @Serializable
    private class Box(
        val boss: String,
        val members: List<Member>,
        val ces: List<JsonElement>,
        val parties: List<Seed>,
        val upgrades: List<Raised>,
    )

    @Serializable
    private class Wearer(val members: List<Int>, val ces: List<JsonElement>)

    @Serializable
    private class Chosen(
        val friend: Int,
        val members: List<List<JsonElement>>,
        val kept: Boolean,
        val forecast: List<Float>,
        val reasons: List<String>,
    )

    /**
     * @param tabs if Lancer and Assassin are good against the enemies
     * @param near whether the chosen friend is good enough
     */
    @Serializable
    private class Wanted(
        val servants: List<Int>,
        val strength: Float,
        val text: String,
        val tabs: List<String>,
        val near: Boolean,
    )

    /**
     * @param friends collection numbers and levels
     * @param parties those that go with any friend
     * @param current the party of another battle, which stays if it is about as good
     */
    @Serializable
    private class Story(
        val boss: String,
        val members: List<Member>,
        val ces: List<JsonElement>,
        val friends: List<List<Int>>,
        val limit: Int?,
        val parties: List<Wearer>,
        val current: List<List<JsonElement>>,
        val plan: Chosen?,
        val wishes: Wanted?,
    )

    private inline fun <reified T> samples(name: String) =
        Json.decodeFromString<List<T>>(File("src/test/resources/decks/$name.json").readText())

    private fun ce(json: JsonElement) = (json as? JsonArray)?.let {
        DeckCeKey(it[0].jsonPrimitive.int, it[1].jsonPrimitive.boolean)
    }

    private fun number(ce: JsonElement) = (ce as? JsonArray)?.get(0)?.jsonPrimitive?.int

    private fun assertClose(expected: Double, actual: Double, what: String) =
        assertTrue(abs(expected - actual) <= 2e-6 * max(1.0, abs(expected)), "$what is $actual instead of $expected")

    @TestFactory
    fun parties() = samples<Party>("parties").mapIndexed { i, party ->
        dynamicTest("$i ${party.boss}") {
            val deck = Deck(party.members.map { it.servant() }, party.ces.map(::ce))
            val numbers = DeckEncoder(Decks.book, Decks.quest(party.boss)).encode(deck)

            assertEquals(party.features.size, numbers.size)
            party.features.forEachIndexed { n, expected -> assertClose(expected, numbers[n].toDouble(), "number $n") }
            val forecast = Decks.net.rate(listOf(numbers)).single()
            assertEquals(party.forecast[0], forecast.win, 2e-4f)
            assertEquals(party.forecast[1], forecast.strength, 2e-4f)
        }
    }

    @TestFactory
    fun scores() = samples<Score>("scores").mapIndexed { i, sample ->
        dynamicTest("$i ${sample.boss}") {
            val builder = DeckBuilder(Decks.book, Decks.quest(sample.boss), emptyList(), emptyList())
            sample.members.forEachIndexed { n, member ->
                val servant = member.servant()
                assertClose(sample.attack[n], builder.attackScore(servant), "attack of ${member.number}")
                assertClose(sample.support[n], builder.supportScore(servant), "support of ${member.number}")
            }
        }
    }

    @TestFactory
    fun `the same parties and upgrades`() = samples<Box>("seeds").mapIndexed { i, box ->
        dynamicTest("$i ${box.boss}") {
            val quest = Decks.quest(box.boss)
            val roster = box.members.map { it.servant() }
            val builder = DeckBuilder(Decks.book, quest, roster, box.ces.mapNotNull(::ce))

            assertEquals(box.parties.map { it.members to it.ces.map(::ce) }, builder.partyIndices())

            val found = DeckPlanner(
                Decks.book,
                Decks.net,
            ).candidates(roster, builder, quest, DeckPlanner.MAX_CANDIDATES)
            assertEquals(
                box.upgrades.map {
                    listOf(
                        it.number,
                        it.level,
                        if (it.action ==
                            "append2"
                        ) {
                            10
                        } else {
                            0
                        },
                        it.grails,
                        it.counters,
                    )
                },
                found.map {
                    val isAppend = it.after.growth.append2 != it.before.growth.append2
                    listOf(it.before.number, it.after.growth.level, if (isAppend) 10 else 0, it.grails, it.countersBoss)
                },
            )
        }
    }

    @TestFactory
    fun `the same friends and parties for the story`() = samples<Story>("stories").mapIndexed { i, story ->
        dynamicTest("$i ${story.boss} ${story.friends.size} friends, ${story.members.size} servants, ${story.limit}") {
            val quest = Decks.quest(story.boss)
            val servants = story.members.map { it.servant() }
            val ces = story.ces.mapNotNull(::ce)
            val costs = PartyCosts(AccountSamples.catalog)
            val limit = story.limit?.let { DeckLimit(it) { servant, ce -> costs.of(servant.number, ce?.number) } }

            val parties = DeckBuilder(Decks.book, quest, servants, ces, limit).partiesForSupport()
            assertEquals(
                story.parties.map { party -> party.members.map { story.members[it].number } to party.ces.map(::ce) },
                parties.map { party -> party.members.map { it.number } to party.ces },
            )

            val friends = story.friends.map { (servant, level) -> StoryFriend(servant, level) }
            val planner = StoryPlanner(Decks.book, Decks.net)
            if (story.plan == null) {
                assertFailsWith<IllegalArgumentException> {
                    planner.plan(DeckRoster(servants, ces), quest, friends, limit)
                }
                return@dynamicTest
            }
            val current = story.current.map { (servant, level, ce) ->
                val key = number(ce)?.let { number ->
                    // Where all limit breaks make no difference for the simulator, FGAgent doesn't say which one it is
                    val isFull = (ce as JsonArray)[1].jsonPrimitive.booleanOrNull
                    ces.first { it.number == number && it.full == (isFull ?: it.full) }
                }
                PartyMember(servant.jsonPrimitive.int, level.jsonPrimitive.int, key?.number, key?.full == true)
            }
            val plan = planner.plan(DeckRoster(servants, ces), quest, friends, limit, current)
            assertEquals(story.plan.reasons, plan.reasons { "No.$it" })
            assertEquals(story.plan.kept, plan.isKept)
            assertEquals(story.plan.friend, plan.friend.servant)
            assertEquals(
                story.plan.members.map { (servant, level, ce) ->
                    listOf(servant.jsonPrimitive.int, level.jsonPrimitive.int, number(ce))
                },
                plan.members.map { listOf(it.servant, it.level, it.craftEssence) },
            )
            // Where all limit breaks make no difference for the simulator, FGAgent takes any of them
            story.plan.members.zip(plan.members) { expected, member ->
                (expected[2] as? JsonArray)?.get(1)?.jsonPrimitive?.booleanOrNull?.let {
                    assertEquals(it, member.isFull)
                }
            }
            assertEquals(story.plan.forecast[0], plan.forecast.win, 2e-4f)
            assertEquals(story.plan.forecast[1], plan.forecast.strength, 2e-4f)

            val everybody = Decks.book.servants(rarity = 5).filter { it in AccountSamples.catalog.servants }
            val wishes = planner.wishes(DeckRoster(servants, ces), quest, everybody, limit, current)
            assertEquals(story.wishes!!.servants, wishes.servants)
            assertEquals(story.wishes.strength, wishes.strength, 2e-4f)
            assertEquals(story.wishes.text, wishes.text { "No.$it" })
            assertEquals(
                story.wishes.tabs,
                wishes.tabs(listOf(SupportClass.Lancer, SupportClass.Assassin)).map { it.name.lowercase() },
            )
            assertEquals(story.wishes.near, wishes.isNear(plan))
        }
    }

    @Test
    fun `the battles that come after one`() {
        val keys = Decks.stories.wars.sortedBy { it.id }.flatMap { it.battles }.map { it.key }
        fun after(key: String) = Decks.stories.after(key).map { it.key }

        assertEquals(keys.drop(1), after(keys.first()))
        // From one chapter into the next one
        val last = Decks.stories.wars.first().battles.last().key
        assertEquals(Decks.stories.wars[1].battles.first().key, after(last).first())
        assertEquals(emptyList(), after(keys.last()))
        assertEquals(emptyList(), after("no such battle"))
    }

    @Test
    fun `every servant and battle can be used`() {
        assertEquals(12, Decks.book.bosses.size)
        assertEquals(27, Decks.stories.wars.size)
        for (battle in Decks.stories.wars.flatMap { it.battles }) {
            assertTrue(battle.title.isNotBlank(), battle.key)
            assertTrue(Decks.stories.quest(battle).waves.isNotEmpty())
        }
        assertNotNull(Decks.book.servant(1, DeckGrowth(1)))
        assertNull(Decks.book.servant(99999, DeckGrowth(1)))
    }
}

object Decks {
    /** Those that the pictures of the Korean app are for */
    val readable by lazy {
        val pictures = checkNotNull(File("../app/src/main/assets/Kr/ces").list()).map { it.removeSuffix(".png") }

        book.readableCraftEssences(pictures)
    }

    private fun asset(path: String) = File("../app/src/main/assets/$path")

    val book by lazy { DeckBook.parse(asset("decks/decks.json").readText()) }
    val stories by lazy { DeckStories.parse(asset("decks/story.json").readText()) }
    val sideQuests by lazy { SideQuests.parse(asset("decks/quests.json").readText()) }
    val net by lazy(::newNet)

    fun newNet() = DeckNet(asset("ai/deck_net.onnx").readBytes())

    fun quest(key: String) = stories.battle(key)?.let(stories::quest) ?: book.bosses.single { it.key == key }.quest
}
