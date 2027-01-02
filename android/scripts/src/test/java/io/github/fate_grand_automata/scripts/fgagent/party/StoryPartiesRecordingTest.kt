package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetup
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.NextQuest
import io.github.fate_grand_automata.scripts.fgagent.PartyNews
import io.github.fate_grand_automata.scripts.fgagent.PartyTooSmallException
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.QuestNotes
import io.github.fate_grand_automata.scripts.fgagent.QuestRowReader
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.clearAllMocks
import io.mockk.clearConstructorMockk
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkConstructor
import io.mockk.unmockkConstructor
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import java.io.File
import java.util.Locale
import kotlin.random.Random
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * Whom the app picks, which party it puts in and what it says about that, compared with `party/story_parties.txt`.
 * The code from before the models were behind the contract has written that, so it shows whether anything changes on
 * the way there.
 *
 * It says what the app does and not how: that nobody has an answer looks the same whether there is no chooser or one
 * without tabs, and what is logged before the tabs are known counts as one step.
 *
 * With other models or game data the answers are different ones. The file that a failed test leaves in `build` is the
 * new one then.
 */
class StoryPartiesRecordingTest {
    private lateinit var stage: Stage

    /** The real one, but it stays open: it is asked for hundreds of times here. */
    private val net get() = mockk<DeckNet>(relaxUnitFun = true) {
        every { rate(any()) } answers { Decks.net.rate(firstArg()) }
    }

    /** The screens are read and tapped elsewhere. Here they show and do what the [stage] says. */
    @BeforeEach
    fun replaceScreens() {
        mockkConstructor(PartyWalk::class, QuestRowReader::class)
        every { anyConstructed<QuestRowReader>().read(any(), any()) } answers { stage.nextQuest }
        every { anyConstructed<PartyWalk>().number() } returns STORY_PARTY
        every { anyConstructed<PartyWalk>().show(any()) } returns Unit
        every { anyConstructed<PartyWalk>().bringSupportToFront(any()) } returns Unit
        every { anyConstructed<PartyWalk>().putHere(any(), any(), any(), any()) } answers { stage.putHere(lastArg()) }
    }

    @AfterEach
    fun restoreScreens() = unmockkConstructor(PartyWalk::class, QuestRowReader::class)

    @Test
    fun `the same friends and parties as before`() {
        val cases = situations.map { (name, play) -> name to { Stage().apply(play) } } +
            (1..RANDOM_CASES).map { seed -> "random $seed" to { randomRun(Random(seed)) } }
        val now = cases.flatMap { (name, play) ->
            val said = play().said
            // They would keep each other, with all that they were asked, and that is more than fits into the memory
            clearAllMocks(constructorMocks = false)
            clearConstructorMockk(PartyWalk::class, QuestRowReader::class, answers = false)

            listOf("== $name") + said
        }
        val before = RECORDING.takeIf { it.exists() }?.readLines().orEmpty()
        if (now != before) File("build/${RECORDING.name}").writeText(now.joinToString("\n", postfix = "\n"))

        // One by one, as the first difference says more than all of them
        val (old, new) = listOf(before, now).map(::byCase)
        assertEquals(old.keys, new.keys)
        for ((name, lines) in new) {
            assertEquals(old.getValue(name).joinToString("\n"), lines.joinToString("\n"), name)
        }
        // Otherwise it would say nothing
        for (what in listOf("changed", "kept", "fixed", "tabs: nobody knows")) {
            assertTrue(before.count { it.startsWith(what) } >= MIN_OF_EACH, "Hardly any '$what'")
        }
    }

    private fun byCase(lines: List<String>): Map<String, List<String>> {
        val starts = lines.indices.filter { lines[it].startsWith("== ") }

        return starts.zip(starts.drop(1) + lines.size)
            .associate { (from, to) -> lines[from] to lines.subList(from, to) }
    }

    /** A run of the app, with the game around it */
    private inner class Stage(
        var account: Account =
            Account(listOf(MASH, ARASH, 64, 17, 26, 12).map { OwnedServant(it, 50) } + OwnedServant(ARCUEID, 90)),
        var pick: PartyPick = PartyPick.Ai,
    ) {
        /** What the app did, with the log */
        val said = mutableListOf<String>()
        var lastParty: BattleSetup? = null

        /** What the quest list shows. `null` = it can't be read */
        var nextQuest: NextQuest? = null

        /** What the party screen shows, and where the support is there */
        var inGame: ShownParty = emptyMap()
        var supportPlace = SUPPORT

        /** What the game lets a party cost */
        var limit = LIMITS.last()

        init {
            stage = this
        }

        private val api = mockk<HarnessApi>(relaxUnitFun = true) {
            every { prefs } returns mockk<IPreferences> {
                every { parties[any()] } answers { pick }
                every { scriptMode } returns ScriptModeEnum.AiDaily
                every { recommendedParty } returns STORY_PARTY
                every { gameServer } returns GameServer.Kr
                every { storyMysticCodes } returns false
            }
            every { talk } returns mockk<RunTalk> {
                every { say(any()) } answers {
                    val text = firstArg<String>()
                    // The app did the same before, but it didn't say why
                    if (!text.startsWith("Nobody to look for: ")) said += "  $text"
                }
            }
            val picture = mockk<Pattern>(relaxUnitFun = true) { every { pixels() } returns Pixels(1, 1, ByteArray(1)) }
            every { images } returns mockk<IImageLoader> {
                every { get(any(), any()) } returns picture
            }
            every { pictures } returns mockk<Pictures> pictures@{
                every { this@pictures.has(any()) } returns true
                every { this@pictures[any()] } returns picture
                every { folder(any(), any()) } returns (0..9).associate { "$it" to picture }
            }
        }
        private val accounts = mockk<AccountFiles> {
            every { account() } answers { account }
            every { catalog } returns AccountSamples.catalog
            every { setPartyLimit(any()) } answers { account = account.copy(partyLimit = firstArg()) }
            every { setOwnParty(any(), any()) } answers {
                val (number, party) = firstArg<Int>() to secondArg<SeenParty>()
                said += "party $number is ${party.members.text()}"
                account = account.copy(ownParties = account.ownParties + (number to party))
            }
            every { setStoryParty(any(), any()) } answers {
                said += "party ${firstArg<Int>()} has ${secondArg<List<PartyMember>>().text()}"
                account = account.withStoryParty(firstArg(), secondArg())
            }
        }
        private val button = object : RunButton {
            override var status: RunStatus? = RunStatus(RunActivity.Party)
                set(value) {
                    field = value
                    value?.party?.let { said += it.text() }
                }
            override var scan: ScanReport? = null
        }
        private val files = mockk<AiFiles> {
            every { tables } returns TABLES
            every { questLetters } returns LETTERS
            every { storyBattles } returns emptyList()
            every { lastParty() } answers { lastParty }
        }
        private val decks = mockk<DeckFiles> {
            every { deckBook } returns Decks.book
            every { sideQuests } returns Decks.sideQuests
            every { deckStories } returns Decks.stories
        }
        val parties = StoryParties(
            api,
            hud = mockk { every { screenshot() } returns mockk { every { width } returns 1280 } },
            screen = mockk(),
            accounts,
            files,
            decks,
            scanner = mockk { every { readers } returns mockk(relaxed = true) },
            finder = mockk { every { partyScreen.supportPlace(any(), any()) } answers { supportPlace } },
            shown = mockk {
                every { read(any()) } answers { inGame }
                every { readable } returns Decks.readable
            },
            button = button,
            models = CheckedModels(
                CurrentModels(
                    nets = mockk {
                        every { formatOf(any()) } answers { BundledModel.usual(firstArg()).format }
                        every { openDeckNet() } returns net
                    },
                    files,
                    decks,
                    accounts,
                ),
            ),
            missing = MissingServants(accounts),
        )
        val notes = QuestNotes(files, decks, parties)

        fun daily(level: Int = 40) = notes.daily(DailyQuest(DailyQuest.Kind.Qp, level, 200), row = null)

        fun unknownQuest() = parties.note(emptyList())

        fun story(quest: NextQuest?) {
            nextQuest = quest
            if (!parties.note(mockk(), Location())) parties.warnOfUnknown()
        }

        /** In the front line before the support, and then behind it */
        fun shows(vararg servants: Int?) {
            inGame = (servants.toList().take(SUPPORT) + 2 + servants.drop(SUPPORT)).withIndex()
                .associate { (place, who) -> place to who?.let(::ShownMember) }
        }

        fun shows(members: List<PartyMember>) {
            supportPlace = SUPPORT
            inGame = (members.indices.map { if (it < SUPPORT) it else it + 1 }).zip(members)
                .associate { (place, who) -> place to ShownMember(who.servant, who.craftEssence) } +
                (SUPPORT to ShownMember(2))
        }

        /** As far as [PartyWalk] can say no */
        fun putHere(membersFor: (Int) -> List<PartyMember>): PartyCost {
            val members = membersFor(limit)
            val cost = PartyCosts(AccountSamples.catalog).of(members)
            if (members.size < SUPPORT) throw PartyException(PartyProblem.TooFewServants)
            if (cost > limit) throw PartyException(PartyProblem.TooExpensive)
            shows(members)

            return PartyCost(cost, limit)
        }

        /**
         * Looks through the support list, as `SupportPicker` does.
         *
         * @param isGone whether the one who was chosen is not in the list any more afterwards
         */
        fun pickFriend(
            friends: List<StoryFriend> = FRIENDS,
            good: List<SupportClass> = emptyList(),
            isGone: Boolean = false,
        ) {
            val chooser = parties.chooser()
            val tabs: List<SupportClass>? = chooser?.tabs(good)
            said += "tabs: ${tabs?.joinToString() ?: "nobody knows"}"
            if (chooser == null || tabs == null) return

            for (inView in friends.chunked(IN_VIEW)) {
                chooser.chooseAtOnce(inView)?.let {
                    said += "friend at once: ${it.text()}"
                    return
                }
            }
            val friend = chooser.choose(friends)
            said += "friend of all ${friends.size}: ${friend?.text() ?: "nobody"}"
            if (friend != null && isGone) chooser.forget()
        }

        /** From the support list to the start of the battle, as `QuestStart` does. */
        fun start(
            friends: List<StoryFriend> = FRIENDS,
            good: List<SupportClass> = emptyList(),
            canGoBack: Boolean = true,
            isGone: Boolean = false,
        ) {
            if (parties.isUnseen()) {
                said += "friend: anybody, to look at the party"
            } else {
                pickFriend(friends, good, isGone)
            }
            if (put(canGoBack)) {
                pickFriend(friends, good, isGone)
                put(canGoBack = false)
            }
        }

        fun put(canGoBack: Boolean): Boolean {
            val isBack = try {
                parties.put(canGoBack)
            } catch (e: PartyTooSmallException) {
                said += "party ${e.number} is too small"
                return false
            }
            said += if (isBack) "back to the friends" else "the battle starts"

            return isBack
        }
    }

    // -- the situations of StoryPartiesTest ---------------------------------------------------------

    private val situations = mapOf<String, Stage.() -> Unit>(
        "a daily quest" to {
            daily()
            start()
        },
        "the hardest battle of a free quest" to {
            val quest = Decks.sideQuests.quests.first { it.name == "예술의 도시" }
            val id = quest.battles.first().key.substringBefore('/').toInt()
            notes.free(FarmQuest.Free(100, mockk(), QuestAtlas.Quest(id, quest.name, 13, 30, emptyMap(), emptyMap())))
            start()
        },
        "a quest with rules" to {
            lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
            parties.note(listOf(Decks.sideQuests.quests.flatMap { it.battles }.first { it.restricted }))
            start()
        },
        "a supporter for a strong servant" to {
            lastParty = BattleSetup(listOf("$MASH", "$ARCUEID", "2", "$ARASH"))
            shows(MASH, ARCUEID, ARASH)
            unknownQuest()
            pickFriend(FRIENDS.take(2))
            pick = PartyPick.Shown
            daily()
            start(FRIENDS.take(2))
        },
        "an early account" to {
            account = Account(servants = listOf(ARCUEID, MASH).map { OwnedServant(it, level = 50) })
            lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
            unknownQuest()
            pickFriend()
            account = Account(servants = listOf(OwnedServant(ARCUEID, level = 90)))
            lastParty = BattleSetup(listOf("$MASH", "2", "$ARASH", "$ARCUEID"))
            pickFriend()
            account = Account(servants = listOf(OwnedServant(MASH, level = 90)))
            lastParty = BattleSetup(listOf("$MASH", "$ARASH", "$ARCUEID"))
            pickFriend()
        },
        "the same quest again" to {
            daily()
            notes.again()
            pickFriend()
        },
        "a party that nobody has seen" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH)
            repeat(2) {
                daily()
                start()
            }
        },
        "somebody has changed the party" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH)
            daily()
            put(canGoBack = true)
            pickFriend()
            shows(MASH, ARASH, 64)
            put(canGoBack = true)
            pickFriend()
            put(canGoBack = false)
        },
        "a support list that was there already" to {
            pick = PartyPick.Shown
            lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
            shows(MASH, ARCUEID, ARASH)
            start()
        },
        "an empty party" to {
            pick = PartyPick.Shown
            for (own in listOf(emptyMap(), mapOf(0 to MASH), mapOf(0 to MASH, 4 to ARASH))) {
                inGame = (own + (SUPPORT to 2)).mapValues { ShownMember(it.value) }
                daily()
                start()
            }
        },
        "no way back" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH)
            repeat(2) {
                daily()
                start(canGoBack = false)
            }
        },
        "somebody is not recognised" to {
            pick = PartyPick.Shown
            shows(ARCUEID, null, ARASH)
            unknownQuest()
            start(FRIENDS.take(2))
            shows(ARCUEID, null, null)
            unknownQuest()
            start(FRIENDS.take(2))
        },
        "the support in the reserve" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH, 64)
            daily()
            start()
            inGame = mapOf(0 to MASH, 1 to ARCUEID, 2 to ARASH, 3 to 2).mapValues { ShownMember(it.value) }
            supportPlace = 3
            daily()
            start()
        },
        "a party from an earlier run" to {
            pick = PartyPick.Own(3)
            val members = listOf(PartyMember(MASH, 50), PartyMember(ARCUEID, 90), PartyMember(ARASH, 50))
            account = account.copy(ownParties = mapOf(3 to SeenParty.put(members)))
            shows(members)
            daily()
            start()
        },
        "an unknown quest with the party of the model" to {
            shows(MASH, ARCUEID)
            unknownQuest()
            start()
            account = account.copy(storyParty = listOf(PartyMember(MASH, 50), PartyMember(ARCUEID, 90)))
            unknownQuest()
            start()
        },
        "after a raise" to {
            val members = listOf(MASH, ARCUEID, ARASH, 64, 17).map { PartyMember(it, 50) }
            account = account.copy(storyParty = members, isPartyOutdated = true)
            shows(members)
            daily()
            start()
        },
        "the party of the game" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH)
            unknownQuest()
            parties.isUnseen()
            parties.leaveToGame()
            put(canGoBack = true)
        },
        "the same quest again without its party screen" to {
            pick = PartyPick.Shown
            shows(MASH, ARCUEID, ARASH)
            daily()
            put(canGoBack = false)
            notes.again()
            pickFriend()
        },
    )

    // -- random accounts and battles ----------------------------------------------------------------

    /** Some battles in a row, with what can happen between them */
    private fun randomRun(random: Random): Stage {
        fun chance(percent: Int) = random.nextInt(100) < percent

        val stage = Stage(
            randomAccount(random),
            if (chance(65)) PartyPick.Ai else listOf(PartyPick.Shown, PartyPick.Own(3)).random(random),
        )
        with(stage) {
            limit = account.partyLimit?.takeUnless { chance(20) } ?: LIMITS.random(random)
            val members = if (pick == PartyPick.Ai && account.storyParty.isNotEmpty()) {
                account.storyParty
            } else {
                account.randomParty(random)
            }
            shows(members)
            if (chance(50)) lastParty = BattleSetup(members.take(2).map { "${it.servant}" } + "2")
            var battle = randomBattle(random)
            var friends = randomFriends(random)
            repeat(random.nextInt(1, 4)) { i ->
                if (i > 0) {
                    if (chance(40)) battle = randomBattle(random)
                    if (chance(40)) friends = randomFriends(random)
                    if (chance(40)) raise(account.servants.random(random).number)
                    if (chance(15)) shows(account.randomParty(random))
                    if (chance(30)) {
                        said += "it has lost ${battle.key}"
                        parties.onLost(battle.key)
                    }
                }
                said += "-- ${battle.key}, limit ${account.partyLimit} and $limit, raised ${account.raised}, $pick"
                battle.open(this)
                val good = CLASSES.shuffled(random).take(random.nextInt(4))
                start(friends, good, canGoBack = !chance(20), isGone = chance(10))
            }
            if (chance(15)) {
                said += "-- again"
                notes.again()
                pickFriend(friends)
            }
        }

        return stage
    }

    private fun Stage.raise(servant: Int) {
        said += "No.$servant is raised"
        account = account.copy(
            servants = account.servants.map { if (it.number == servant) it.copy(level = maxOf(it.level, 80)) else it },
            isPartyOutdated = true,
            raised = account.raised + servant,
        )
    }

    /** @param open tells the app about it, as the quest list does */
    private class RandomBattle(val key: String, val open: Stage.() -> Unit)

    private fun randomBattle(random: Random): RandomBattle = when (random.nextInt(100)) {
        in 0..44 -> STORY.random(random).let { battle ->
            // Sometimes it isn't certain which battle of the quest comes
            val all = STORY.filter { it.quest == battle.quest }.takeIf { random.nextInt(4) == 0 } ?: listOf(battle)
            val phase = battle.phase.takeIf { all.size == 1 }

            RandomBattle(battle.key) { story(NextQuest(battle.name, all, phase, battle.place)) }
        }

        in 45..84 -> Decks.sideQuests.quests.random(random).let { quest ->
            val battles = quest.battles(phase = 1)

            RandomBattle(battles.first().key) { parties.note(battles) }
        }

        in 85..89 -> RandomBattle("nothing known") { unknownQuest() }

        in 90..94 -> RandomBattle("a name that nobody can read") { story(null) }

        else -> STORY.random(random).copy(key = "9999999/1", limited = false).let { battle ->
            RandomBattle(battle.key) { story(NextQuest(battle.name, listOf(battle), 1)) }
        }
    }

    private fun randomFriends(random: Random): List<StoryFriend> {
        val count = if (random.nextInt(3) == 0) random.nextInt(1, 4) else random.nextInt(8, 31)

        return List(count) {
            val from = if (random.nextInt(4) > 0) STRONG else SERVANTS

            StoryFriend(from.random(random), if (random.nextInt(3) > 0) 90 else random.nextInt(1, 121))
        }.distinct()
    }

    private fun randomAccount(random: Random): Account {
        val isEarly = random.nextInt(3) == 0
        val count = if (isEarly) random.nextInt(2, 9) else random.nextInt(10, 50)
        val servants = (listOf(MASH) + SERVANTS.shuffled(random).take(count)).distinct().map {
            OwnedServant(
                it,
                level = if (isEarly) random.nextInt(1, 50) else listOf(1, 20, 50, 70, 80, 90).random(random),
                maxLevel = 90,
                np = random.nextInt(1, 6),
                skills = List(3) { random.nextInt(1, 11) },
                lockedSkills = if (random.nextInt(3) == 0) listOf(3) else emptyList(),
            )
        }
        val craftEssences = CRAFT_ESSENCES.shuffled(random).take(random.nextInt(8)).map { number ->
            val copies = random.nextInt(1, 4)
            val full = random.nextInt(copies + 1)

            OwnedCraftEssence(number, copies, limitBreaks = if (full > 0) 4 else 0, level = 20, fullCopies = full)
        }
        val account = Account(
            servants,
            craftEssences,
            partyLimit = LIMITS.random(random).takeIf { random.nextInt(4) > 0 },
        )
        if (random.nextInt(3) == 0) return account

        val party = account.randomParty(random)
        // Somebody who was raised since then has another level now
        val old = if (random.nextInt(4) == 0) party.map { it.copy(level = 1) } else party
        val raised = servants.shuffled(random).take(random.nextInt(3)).map { it.number }

        return account.withStoryParty(STORY_PARTY, old).copy(
            isPartyOutdated = random.nextInt(3) == 0,
            raised = raised.toSet() - old.take(SUPPORT).map { it.servant }.toSet(),
        )
    }

    private fun Account.randomParty(random: Random): List<PartyMember> {
        val left = craftEssences.shuffled(random).toMutableList()

        // The strongest ones, as a player would do it
        return servants.shuffled(random).sortedByDescending { it.level / 40 }.take(random.nextInt(2, 6)).map {
            val ce = if (random.nextInt(3) == 0) left.removeFirstOrNull() else null

            PartyMember(it.number, it.level, ce?.number, isFull = ce != null && ce.fullCopies > 0)
        }
    }

    private companion object {
        /** The place of the support */
        const val SUPPORT = 2
        const val STORY_PARTY = 15
        const val MASH = 1
        const val ARASH = 16
        const val ARCUEID = 351

        /** Friends on the screen at the same time */
        const val IN_VIEW = 5
        const val RANDOM_CASES = 100
        const val MIN_OF_EACH = 10

        /** The last one is enough for every party. */
        val LIMITS = listOf(15, 30, 50, 75, 100, 200)
        val CLASSES = SupportClass.entries.filter { it in SupportClass.Saber..SupportClass.Extra }

        /** Artoria, Koyanskaya of Light, Oberon and Emiya */
        val FRIENDS = listOf(2, 314, 316, 11).map { StoryFriend(it, 90) }

        val RECORDING = File("src/test/resources/party/story_parties.txt")
        val TABLES = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        val LETTERS = QuestLetters(File("../app/src/main/assets/quests/letters.bin").readBytes())
        val STORY = File("../app/src/main/assets/story").listFiles()!!.sorted()
            .flatMap { StoryBattle.parse(it.readText()) }

        /** Also those that the simulator doesn't know */
        val SERVANTS = AccountSamples.catalog.servants.keys.sorted()
        val STRONG = Decks.book.servants(rarity = 5).filter { it in AccountSamples.catalog.servants }
        val CRAFT_ESSENCES = AccountSamples.catalog.craftEssences.keys.sorted().filter { number ->
            listOf(true, false).any { Decks.book.craftEssence(DeckCeKey(number, it)) != null }
        }

        fun StoryFriend.text() = "No.$servant Lv.$level"

        fun List<PartyMember>.text() = joinToString {
            "No.${it.servant} Lv.${it.level}" + it.craftEssence?.let { ce -> " + CE $ce" }.orEmpty() +
                if (it.isFull) " full" else ""
        }

        /** Another processor may round the last digits in another way. */
        fun text(win: Float?) = win?.let { "%.3f".format(Locale.ROOT, it) } ?: "?"

        fun PartyNews.text() = when (this) {
            is PartyNews.Looking -> "looking at party $number"
            is PartyNews.Kept -> "kept: party $number, win ${text(win)}"
            is PartyNews.Changed -> "changed: party $number, win ${text(win)}, now ${text(before)}"
            is PartyNews.Fixed -> "fixed: party $number, win ${text(win)}"
            is PartyNews.Instead -> "instead of party $wanted: party $number"
        }
    }
}
