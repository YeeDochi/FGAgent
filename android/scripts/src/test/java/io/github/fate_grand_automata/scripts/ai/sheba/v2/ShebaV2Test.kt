package io.github.fate_grand_automata.scripts.ai.sheba.v2

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.NetFiles
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty
import io.mockk.every
import io.mockk.mockk
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import kotlin.math.abs
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ShebaV2Test {
    private val sheba = ShebaV2(NETS, FILES, DECKS, ACCOUNTS)
    private val models = CheckedModels(CurrentModels({ mockk() }, { sheba }, { mockk() }))

    @AfterTest
    fun close() = models.close()

    private fun ask(question: PartyQuestion) = models.party(question, COSTS)

    private fun answer(question: PartyQuestion) = assertNotNull(ask(question))

    /** Enough for a party, with somebody of every price */
    private val servants = listOf(1, 2, 11, 12, 17, 26, 64, ARCUEID).map { OwnedServant(it, level = 50, maxLevel = 60) }
    private val account = Account(
        servants,
        listOf(OwnedCraftEssence(KALEIDOSCOPE, 2, limitBreaks = 4, level = 60, fullCopies = 1)),
        mysticCodes = listOf("chaldea", "decisive_battle"),
        partyLimit = 100,
    )
    private val question = PartyQuestion(
        account,
        Decks.quest("1000103/1"),
        current = null,
        mayChange = true,
        wasLost = false,
        friends = listOf(StoryFriend(ARCUEID, 90), StoryFriend(KOYANSKAYA, 80), StoryFriend(11, 60)),
    )

    /** `scripts/export_sheba_v2_cases.py` */
    @Test
    fun `the model gets the numbers that it has learned with, and its party is the answer`() {
        assertTrue(CASES.size >= 20)
        for (case in CASES) {
            val asked = case.question()
            val inputs = sheba.encoder.encode(sheba.battleOf(asked.battle!!), sheba.choices(asked, asked.friends))

            assertEquals(case.inputs.keys, inputs.keys)
            for ((name, expected) in case.inputs) {
                val found = numbersOf(inputs.getValue(name))
                assertEquals(expected.size, found.size, "${case.battle} $name")
                expected.zip(found).forEachIndexed { i, (a, b) ->
                    assertTrue(abs(a - b) <= 1e-4, "${case.battle} $name[$i] is $b instead of $a")
                }
            }

            val answer = answer(asked)
            val (friend, members) = case.party()
            assertEquals(friend, answer.friend, case.battle)
            assertEquals(members, answer.members, case.battle)
            assertContains(
                answer.notes.last(),
                "모델 점수 %.2f".format(case.outputs.getValue("win_score").single()),
                message = case.battle,
            )
            assertNull(answer.win)
            assertNull(answer.winNow)
            val code = MysticCodeBook.NAMES[case.codes[case.outputs.getValue("mc_pick").single().toInt()]]
            if (code != null) assertTrue(answer.notes.any { code in it })
        }
    }

    private fun numbersOf(rows: Any): List<Double> = when (rows) {
        is FloatArray -> rows.map { it.toDouble() }
        is LongArray -> rows.map { it.toDouble() }
        is BooleanArray -> rows.map { if (it) 1.0 else 0.0 }
        is Array<*> -> rows.flatMap { numbersOf(it!!) }
        else -> error("$rows")
    }

    @Test
    fun `only the friend is chosen for a party that stays`() {
        val party = listOf(12, 1, 64).map { PartyMember(it, 50) }
        val fixed = question.copy(current = SeenParty.put(party), mayChange = false)

        val answer = answer(fixed)

        assertEquals(emptyList(), answer.members)
        // It is about another order, and other Craft Essences
        assertNull(answer.win)
        assertEquals(setOf(12, 1, 64), sheba.choices(fixed, fixed.friends).servants.map { it.number }.toSet())
    }

    @Test
    fun `a party that stays may cost more than was read, and has only its own Craft Essences`() {
        val dear = listOf(PartyMember(2, 50, KALEIDOSCOPE, isFull = true), PartyMember(ARCUEID, 50))
        val fixed = question.copy(account.copy(partyLimit = 10), current = SeenParty.put(dear), mayChange = false)

        val choices = sheba.choices(fixed, fixed.friends)

        assertEquals(listOf(ShebaCe(KALEIDOSCOPE, isFull = true, level = 60)), choices.craftEssences)
        assertEquals(COSTS.of(dear), choices.limit)
        assertContains(fixed.friends, answer(fixed).friend)
    }

    @Test
    fun `nobody can be chosen for a party that nobody knows`() {
        assertFailsWith<NoAnswerException> { ask(question.copy(mayChange = false)) }
    }

    /** The rule of today answers without its net, which [NETS] doesn't have. */
    @Test
    fun `a battle that nothing is known about`() {
        val strong = account.copy(servants = servants + OwnedServant(8, 90))
        val party = SeenParty.put(listOf(PartyMember(8, 90), PartyMember(1, 50)))
        val unknown = question.copy(strong, battle = null, current = party, mayChange = false)

        assertTrue(models.lookFor(unknown).tabs.size >= 2)
        assertContains(unknown.friends, answer(unknown).friend)
        assertFailsWith<NoAnswerException> { ask(unknown.copy(current = null)) }
    }

    @Test
    fun `looks on until the friend is there whom it would pick of all`() {
        val somebody = question.copy(friends = listOf(StoryFriend(11, 60)), canLookOn = true)
        assertNull(ask(somebody))

        val wishes = ACCOUNTS.catalog.servants.values.filter { it.rarity == 5 }.map { StoryFriend(it.number, 90) }
        val best = answer(question.copy(friends = wishes)).friend
        assertEquals(best, answer(somebody.copy(friends = somebody.friends + best)).friend)

        // Then it has to be one of them
        assertEquals(somebody.friends.single(), answer(somebody.copy(canLookOn = false)).friend)
    }

    @Test
    fun `the tabs to look at`() {
        val tabs = models.lookFor(question.copy(friends = emptyList())).tabs

        assertEquals(SupportClass.All, tabs.first())
        assertEquals(3, tabs.size)
    }

    @Test
    fun `a defeat changes nothing, as the model does not know of it`() {
        val first = answer(question)
        val again = answer(question.copy(wasLost = true, current = SeenParty.put(first.members)))

        assertEquals(first.friend, again.friend)
        assertEquals(first.members, again.members)
    }

    @Test
    fun `its own party stays for other battles until something speaks against it`() {
        val first = answer(question)
        val next = question.copy(battle = Decks.quest(OTHER_BATTLE), current = SeenParty.put(first.members))
        val new = ShebaV2(NETS, FILES, DECKS, ACCOUNTS).use { assertNotNull(it.party(next)).members }
        assertNotEquals(first.members, new, "The model would pick the same, so this shows nothing")

        assertEquals(first.members, answer(next).members)
        assertContains(answer(next).notes.last(), "그대로 둠")
        assertContains(next.friends, answer(next).friend)
        assertEquals(3, models.lookFor(next.copy(friends = emptyList())).tabs.size)

        fun changes(question: PartyQuestion) {
            answer(this.question)
            assertFalse(answer(question).notes.any { "그대로 둠" in it })
        }
        changes(next.copy(wasLost = true))
        changes(next.copy(account.copy(servants = servants + OwnedServant(8, 1))))
        changes(next.copy(account.copy(servants = servants.map { if (it.number == 12) it.copy(level = 60) else it })))
        changes(next.copy(current = SeenParty.put(first.members.reversed())))
        changes(next.copy(current = null))
    }

    @Test
    fun `small accounts`() {
        for (count in 2..4) {
            val answer = answer(question.copy(account.copy(servants = servants.take(count))))

            assertEquals(servants.take(count).map { it.number }.toSet(), answer.members.map { it.servant }.toSet())
        }
        assertFailsWith<NoAnswerException> { ask(question.copy(account.copy(servants = servants.take(1)))) }
        assertFailsWith<NoAnswerException> { ask(question.copy(account.copy(servants = emptyList()))) }
    }

    @Test
    fun `whoever is not in the tables is left out`() {
        val new = question.copy(
            account.copy(
                servants = servants + OwnedServant(UNKNOWN, 90),
                craftEssences = account.craftEssences + OwnedCraftEssence(UNKNOWN, 5, 4, 100, 5),
                mysticCodes = account.mysticCodes + "atlas_99999",
            ),
            friends = question.friends + StoryFriend(UNKNOWN, 120),
        )

        assertSame(answer(question), answer(new))
        val stranger = question.copy(friends = listOf(StoryFriend(UNKNOWN, 120)))
        assertFailsWith<NoAnswerException> { ask(stranger) }
        assertNull(ask(stranger.copy(canLookOn = true)))
    }

    private fun assertSame(expected: PartyAnswer, found: PartyAnswer) {
        assertEquals(expected.friend, found.friend)
        assertEquals(expected.members, found.members)
        assertEquals(expected.notes, found.notes)
    }

    /** The contract allows it, and so does the game. */
    @Test
    fun `the friend may be somebody whom the account has too`() {
        val alone = question.copy(
            account.copy(servants = servants.filter { it.number in setOf(ARCUEID, 1) }),
            friends = listOf(StoryFriend(ARCUEID, 90)),
        )

        val answer = answer(alone)

        assertEquals(ARCUEID, answer.friend.servant)
        assertEquals(setOf(ARCUEID, 1), answer.members.map { it.servant }.toSet())
    }

    @Test
    fun `there is one row for each copy that a party can wear`() {
        fun levels(own: OwnedCraftEssence) = ShebaCe.of(own).map { it.isFull to it.level }

        assertEquals(
            listOf(true to 60, true to 1, false to 1),
            levels(OwnedCraftEssence(KALEIDOSCOPE, 3, limitBreaks = 4, level = 60, fullCopies = 2)),
        )
        assertEquals(
            listOf(false to 20) + List(4) { false to 1 },
            levels(OwnedCraftEssence(KALEIDOSCOPE, 99, limitBreaks = 1, level = 20, fullCopies = 0)),
        )
    }

    /** On the phone somebody wore a usual Kaleidoscope while a full one was left. The model alone does that in some battles. */
    @Test
    fun `nobody wears a usual copy while a full one is left`() {
        val rich = account.copy(
            craftEssences = listOf(OwnedCraftEssence(KALEIDOSCOPE, 4, limitBreaks = 4, level = 100, fullCopies = 2)),
        )
        val battles = Decks.stories.wars.flatMap { it.battles }.filterIndexed { i, _ -> i % 40 == 0 }
        var wearers = 0
        for (battle in battles) {
            ShebaV2(NETS, FILES, DECKS, ACCOUNTS).use { fresh ->
                val asked = question.copy(rich, battle = Decks.quest(battle.key))
                val worn = assertNotNull(fresh.party(asked)).members.filter { it.craftEssence == KALEIDOSCOPE }
                wearers += worn.size
                assertEquals(minOf(worn.size, 2), worn.count { it.isFull }, battle.key)
            }
        }
        assertTrue(wearers > battles.size)
    }

    @Test
    fun `an account without Craft Essences and Mystic Codes`() {
        val answer = answer(question.copy(account.copy(craftEssences = emptyList(), mysticCodes = emptyList())))

        assertTrue(answer.members.all { it.craftEssence == null })
    }

    @Test
    fun `a party stays within its cost, or costs what it likes if that is not known`() {
        for (limit in listOf(10, 20, 40, 60, 80)) {
            val answer = answer(question.copy(account.copy(partyLimit = limit)))

            assertTrue(COSTS.of(answer.members) <= limit)
        }
        val unknown = question.copy(account.copy(partyLimit = null))
        assertEquals(ShebaEncoder.COST_SCALE, sheba.choices(unknown, unknown.friends).limit)
        assertEquals(5, answer(unknown).members.size)
    }

    /** Only the waves are cut differently there: the battles of the story have them as the game does. */
    @Test
    fun `a battle that is not in the story`() {
        val quest = Decks.quest("1000103/1")
        val other = question.copy(battle = DeckQuest("1/1", quest.field, quest.waves))

        assertSame(answer(question), answer(other))
    }

    /** The two sides of the app have different numbers for them. */
    @Test
    fun `the app has what is in the tables`() {
        // Servants who came to the game after the training are left out of the choices
        val (servants, strangers) = ACCOUNTS.catalog.servants.keys.partition(sheba.encoder::knows)
        assertTrue(strangers.all { it > servants.max() }, "$strangers")
        val known = ACCOUNTS.catalog.craftEssences.keys.filter { sheba.encoder.knows(ShebaCe(it, false, 1)) }
        assertEquals(786, known.size)
        assertTrue(MysticCodeBook.PRIORITY.all(sheba.encoder::knowsMysticCode))
        val dear = known.filter { sheba.encoder.costOf(ShebaCe(it, false, 1)) != COSTS.of(MASH, it) }
        assertEquals(emptyList(), dear)
        for (number in servants) {
            assertEquals(COSTS.of(number, null), sheba.encoder.costOf(OwnedServant(number)), "No.$number")
        }
    }

    @Test
    fun `it knows a file of its own format, and no other`() {
        val old = asset(NetFiles.PARTIES).readBytes()

        assertFailsWith<IllegalArgumentException> { ShebaV2.open(old) }
        assertFalse(runCatching { ShebaV2.open(byteArrayOf(1)) }.isSuccess)
        ShebaV2.open(asset(ShebaV2.MODEL).readBytes()).close()
        assertEquals(AiModel.Parties, ShebaV2.kind)
    }

    @Test
    fun `it is checked before a run`() {
        sheba.prepare()

        val withoutTables = nets { path -> if (path == ShebaV2.TABLES) error("There is no $path") else asset(path) }
        assertFailsWith<IllegalStateException> { ShebaV2.check(withoutTables) }
    }

    @Serializable
    private class Case(
        val battle: String,
        val limit: Int,
        val servants: List<Servant>,
        val friends: List<Friend>,
        val craftEssences: List<Ce>,
        val mysticCodes: List<Int>,
        val inputs: Map<String, List<Double>>,
        val outputs: Map<String, List<Double>>,
    ) {
        @Serializable
        class Servant(
            val id: Int,
            val number: Int,
            val level: Int,
            val np: Int,
            val skills: List<Int>,
            val appends: List<Int>,
            val fouHp: Int,
            val fouAtk: Int,
        )

        @Serializable
        class Friend(val number: Int, val level: Int)

        @Serializable
        class Ce(val id: Int, val copies: Int, val full: Int, val level: Int)

        val codes = mysticCodes.map { id ->
            MysticCodeBook.PRIORITY.find { ShebaEncoder.idOfMysticCode(it) == id } ?: "${MysticCodeBook.OTHER}$id"
        }

        private fun numberOf(ce: Ce) = ACCOUNTS.catalog.craftEssences.values.single {
            it.picture == "f_${ce.id}0"
        }.number

        fun question() = PartyQuestion(
            Account(
                servants.map {
                    val details = ServantDetails(it.fouHp, it.fouAtk)
                    OwnedServant(
                        it.number,
                        it.level,
                        it.level,
                        it.np,
                        it.skills,
                        appends = it.appends,
                        details = details,
                    )
                },
                craftEssences.map {
                    OwnedCraftEssence(numberOf(it), it.copies, if (it.full > 0) 4 else 0, it.level, it.full)
                },
                mysticCodes = codes,
                partyLimit = limit,
            ),
            Decks.quest(battle),
            current = null,
            mayChange = true,
            wasLost = false,
            friends = friends.map { StoryFriend(it.number, it.level) },
        )

        fun party(): Pair<StoryFriend, List<PartyMember>> {
            val picks = outputs.getValue("svt_picks").map { it.toInt() }
            val own = picks.filter { it < servants.size }.map(servants::get)
            val copies = craftEssences.flatMap { ce -> List(ce.copies) { numberOf(ce) to (it < ce.full) } }
            val worn = outputs.getValue("ce_picks").map { copies.getOrNull(it.toInt()) }
            val friend = picks.firstNotNullOf { friends.getOrNull(it - servants.size) }

            return StoryFriend(friend.number, friend.level) to own.zip(worn) { servant, ce ->
                PartyMember(servant.number, servant.level, ce?.first, ce?.second == true)
            }
        }
    }

    private companion object {
        const val MASH = 1
        const val OTHER_BATTLE = "3000115/2"
        const val ARCUEID = 351
        const val KOYANSKAYA = 314
        const val KALEIDOSCOPE = 34
        const val UNKNOWN = 99_999

        fun asset(path: String) = File("../app/src/main/assets/$path")

        val BUNDLED = BundledModel("sheba_v2", ShebaV2.MODEL, ShebaV2)

        fun nets(file: (String) -> File) = NetFiles(
            { file(it).inputStream() },
            chosen = { BUNDLED },
            models = listOf(BUNDLED),
            formats = listOf(ShebaV2),
        )

        val NETS = nets(::asset)
        val FILES = mockk<AiFiles> {
            every { storyBattles } returns
                File("../app/src/main/assets/story").listFiles()!!.flatMap { StoryBattle.parse(it.readText()) }
        }
        val DECKS = mockk<DeckFiles> { every { deckBook } returns Decks.book }
        val ACCOUNTS = mockk<AccountFiles> { every { catalog } returns AccountSamples.catalog }
        val COSTS = PartyCosts(AccountSamples.catalog)
        val CASES: List<Case> by lazy {
            Json.decodeFromString(File("src/test/resources/ai/sheba_v2_cases.json").readText())
        }
    }
}
