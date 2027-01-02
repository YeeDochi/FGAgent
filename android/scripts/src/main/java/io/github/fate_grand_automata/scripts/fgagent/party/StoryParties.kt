package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FriendChooser
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.NextQuest
import io.github.fate_grand_automata.scripts.fgagent.PartyCards
import io.github.fate_grand_automata.scripts.fgagent.PartyFinder
import io.github.fate_grand_automata.scripts.fgagent.PartyNews
import io.github.fate_grand_automata.scripts.fgagent.PartyTooSmallException
import io.github.fate_grand_automata.scripts.fgagent.QuestNotes
import io.github.fate_grand_automata.scripts.fgagent.QuestRowReader
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStoryBattle
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.decks.known
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * The party for the next battle: which battle of the story comes is read from the quest list, and [QuestNotes] tells which one of
 * another quest. The [models] choose a friend and the own servants for it, and those are put into one party before
 * the battle starts.
 *
 * That is for [PartyPick.Ai]. With the others the party stays as it is, and only the friend is chosen for it. So it is with a battle
 * that nothing is known about: then the party goes that was put in last. The support list comes before the party, so a party that
 * nobody has seen yet is looked at first, see [isUnseen]. Who can go to a battle with rules is up to the game.
 */
@ScriptScope
class StoryParties @Inject constructor(
    api: HarnessApi,
    private val hud: BattleHudReader,
    private val screen: LiveMenuScreen,
    private val accounts: AccountFiles,
    private val files: AiFiles,
    private val decks: DeckFiles,
    private val scanner: AccountScanner,
    private val finder: PartyFinder,
    private val shown: ShownPartyReader,
    private val button: RunButton,
    private val models: CheckedModels,
    private val missing: MissingServants,
) : HarnessApi by api {
    private val quests by lazy { QuestRowReader(files.questLetters, files.storyBattles) }
    private val costs by lazy { PartyCosts(accounts.catalog) }
    private val walk by lazy {
        val battleParty = LiveBattlePartyReader(
            // After a scene the button says something else, which is only known on some servers
            (
                listOf(images[Images.StartQuest]) +
                    listOf(Marks.StartQuestSmall, Marks.StartBattle).filter(pictures::has).map(pictures::get)
                ).map { it.pixels() },
            finder.partyScreen,
        )
        val readers = PartyReaders.of(scanner.readers, pictures.folder("item_digits").pixels(), battleParty, shown)

        PartyWalk(screen, readers, costs, ::log)
    }

    private val check = PartyCheck(
        look = {
            val picture = hud.screenshot()

            PartyCheck.Seen(shown.read(picture), finder.partyScreen.supportPlace(picture, centerX = picture.width))
                .also { lastLook = it }
        },
        wait = { 1.seconds.wait() },
        ::log,
        readable = { shown.readable },
    )

    /**
     * What a party can be chosen for
     *
     * @param isLimited whether there are rules for who can go there
     * @param fixed the party that goes whoever would be better, so that only the friend can be chosen. `null` if it can be changed
     */
    private class Target(
        val battle: DeckStoryBattle,
        val quest: DeckQuest,
        val isLimited: Boolean,
        val fixed: List<PartyMember>? = null,
    ) {
        val isFixed get() = fixed != null

        fun with(party: List<PartyMember>) = Target(battle, quest, isLimited, party)
    }

    /** @param title of the battle, `null` if nobody has asked about one */
    private class Choice(val title: String?, val question: PartyQuestion, val answer: PartyAnswer)

    /** What the quest list said last. `null` if that isn't a quest of the story. */
    private var quest: NextQuest? = null

    /** The same for another quest. If it isn't certain which of its battles comes, that is the hardest. */
    private var other: Target? = null

    /** The one that was started last, which the game may offer again */
    private var last: Target? = null

    /** Of the quest that was read from the quest list. `null` if that isn't one of those that are known. */
    var place: StoryBattle.Place? = null
        private set

    /** For the battle that is about to start */
    private var choice: Choice? = null

    /** Whether this run has opened the quest itself. Then the party screen is certain to come after the support list. */
    private var isOpened = false

    /** Whether the game starts the last quest again, without its party screen */
    private var isAgain = false

    /** Whether the party of the battle that is about to start is no business of ours any more: it is ready, or the game's own */
    private var isDone = false

    /** What was seen of the parties in this run, by their number. `null` stands for the one that the game shows. */
    private val seen = mutableMapOf<Int?, SeenParty>()

    /** What the [check] has seen last. It doesn't say itself who was recognised if the party is the expected one. */
    private var lastLook: PartyCheck.Seen? = null

    /**
     * The own servants who are in the recommended party, by collection number: this run has recognised them there or put them in.
     * Who was put in by an earlier run may be gone from the game by now, so the saved party doesn't count.
     */
    private var inRecommended = emptySet<Int>()

    /** Craft Essences that the list of the game did not show in this run, by collection number */
    private val absentCraftEssences = mutableSetOf<Int>()

    /**
     * Whether the [models] have left a party that somebody else has put there. Then that one goes, and not the one
     * that was put in last.
     */
    private var isLeft = false

    /** The own servants who are certain to be in the party of the last battle. `null` if somebody else has chosen them */
    private var inGame: List<PartyMember>? = null

    /** The battle that was started last, as far as the quest list said. If it isn't certain which one, that is the hardest. */
    var started: StoryBattle? = null
        private set

    /**
     * What is known about the enemies of the quest that was opened last. Several if it isn't certain which of its battles comes, and
     * none if nobody knows that quest. A battle that the game starts again has the same ones.
     */
    var expected = emptyList<StoryBattle>()
        private set

    /** Who was in the support list the last time. Most of them are there the next time as well. */
    internal var friends = emptyList<StoryFriend>()

    /** Battles that were lost in this run */
    private val lost = mutableSetOf<String>()

    /** The lists of servants look different on the other servers. */
    val isOn get() = MenuFont.isKnown(prefs.gameServer)

    private val pick get() = prefs.parties[prefs.scriptMode]

    /** Whether the party model may change the party */
    val isChosen get() = isOn && pick == PartyPick.Ai

    /** Which party goes as it is, if none is chosen for the battle. `null` = the one that the game shows */
    private val ownNumber
        get() = when (val pick = pick) {
            PartyPick.Ai -> prefs.recommendedParty.takeIf { accounts.account().storyParty.isNotEmpty() }
            PartyPick.Shown -> null
            is PartyPick.Own -> pick.number
        }

    /** What is known about it, maybe from an earlier run. The party screen tells whether it is still the same. */
    private fun known(number: Int?) = seen[number] ?: accounts.account().run {
        ownParties[number] ?: storyParty.takeIf { number == prefs.recommendedParty && it.isNotEmpty() }
            ?.let(SeenParty::put)
    }

    /**
     * @param at where to tap for the next quest in the quest list, which is on the [screen]
     * @return `false` if its name can't be read, or not yet
     */
    fun note(screen: Pixels, at: Location): Boolean {
        if (!isOn) return true

        isOpened = true
        isAgain = false
        isDone = false
        other = null
        last = null
        quest = quests.read(screen, at)
        expected = quest?.battles.orEmpty()
        quest?.let {
            place = it.place
            log("Next quest: $it")
        }

        return quest != null
    }

    /** @param battles that can come next in a quest outside the story. Empty if nothing is known about it */
    fun note(battles: List<DeckStoryBattle>) {
        isOpened = true
        isAgain = false
        isDone = false
        quest = null
        expected = battles.flatMap(decks.sideQuests::known)
        other = battles.map { Target(it, decks.sideQuests.quest(it), isLimited = it.restricted) }
            .maxByOrNull { target -> target.quest.enemies.sumOf { it.totalHp } }
        last = other
        if (battles.isEmpty()) log("Nothing is known about the enemies of this quest, so no party is chosen for it")
    }

    /** The game starts the quest of the last battle again. It does not show the party then. */
    fun noteAgain() {
        isAgain = true
        other = last?.with(inGame.orEmpty())
    }

    /** The game has put together a party of its own, for a quest that has rules for it. That one stays. */
    fun leaveToGame() {
        choice = null
        isDone = true
    }

    /**
     * The party of the game stays if it is about as good as the best one. After a servant has become stronger it has to be nearly
     * as good, or somebody who was raised could be left out. Where it has lost, the best one goes.
     */
    fun onLost(battle: String) {
        lost += battle
    }

    /** In this run */
    internal fun wasLost(battle: String) = battle in lost

    /** What was read is about a battle that is over */
    fun forgetPlace() {
        place = null
    }

    /** After [note] has failed for good */
    fun warnOfUnknown() {
        place = null
        log("The next quest is not one of those that are known, so no party is chosen for it")
    }

    // -- choosing ---------------------------------------------------------------------------------

    /**
     * Whether the party goes as it is, but nobody has seen it yet. The support list comes before it, so somebody has to be picked only
     * to look at the party, before the right friend can be chosen for it. On a support list that was there already, it could be that the
     * battle starts right after that. So nobody is picked only for a look there, and the party screen says whether to go back.
     */
    fun isUnseen(): Boolean {
        isDone = false
        if (!isOn || isAgain || !isOpened) return false
        val target = target()
        if (target != null && (target.isLimited || isChosen)) return false

        return known(ownNumber) == null
    }

    /** Whether the next quest only takes certain servants, as far as that is known */
    val isLimited get() = target()?.isLimited == true

    /** @return `null` if nobody is asked, so that the strongest friend has to go */
    fun chooser(): FriendChooser? {
        choice = null
        isDone = false
        val target = target()
        if (target?.isLimited == true) {
            // Nobody knows either whom the game will take
            log("${target.battle.title} only allows certain servants, so the party of the game goes")
            return null
        }

        return ModelChooser(target)
    }

    /** What to ask, each simpler than the one before: the next one is only for when that has no answer. */
    private fun questions(target: Target?) = sequence {
        val account = accounts.account()
        fun about(target: Target, party: SeenParty?, mayChange: Boolean) = PartyQuestion(
            // Only somebody new has to be in the list of the game
            if (mayChange) accountToChange() else account,
            target.quest,
            party,
            mayChange,
            wasLost(target.battle.key),
        )

        if (target != null && (target.isFixed || isChosen)) {
            val current = if (isLeft && !target.isFixed) {
                seen[ownNumber]
            } else {
                (target.fixed ?: account.storyParty).asSeen()
            }
            yield(about(target, current, mayChange = !target.isFixed))
        }
        // Without its party screen, it is the party of the last battle
        val party = if (isOn && !isAgain) known(ownNumber) else null
        if (target?.isFixed == false && party?.isComplete == true) {
            if (party.front < FRONT_LINE) {
                yield(about(target, party, mayChange = false))
            } else {
                // This order is what the player wants, but the model only knows friends who fight from the first turn on
                logOnce("The support is in the reserve of the party, so nobody knows how likely it is to win")
            }
        }
        yield(PartyQuestion(account, battle = null, party ?: lastFront(), mayChange = false, wasLost = false))
    }

    /**
     * Without those whom the list of the game does not show. Whoever is in the party already is not looked for there, so they
     * may stay. Without them the model could not compare the party of now with others.
     */
    private fun accountToChange() = missing.present(besides = inRecommended).run {
        if (absentCraftEssences.isEmpty()) {
            this
        } else {
            copy(craftEssences = craftEssences.filter { it.number !in absentCraftEssences })
        }
    }

    /** Who was in front in the last battle, or else who was put in last. `null` if nobody knows either */
    private fun lastFront(): SeenParty? {
        val account = accounts.account()
        val front = files.lastParty()?.party?.take(FRONT_LINE)?.mapNotNull { files.tables.find(it)?.collectionNo }
            ?: return account.storyParty.asSeen()
        val own = front.distinct().mapNotNull { number -> account.servants.find { it.number == number } }
            .map { PartyMember(it.number, it.level) }

        return SeenParty(own, front = own.size, isComplete = false)
    }

    private fun List<PartyMember>.asSeen() = takeIf { it.isNotEmpty() }?.let(SeenParty::put)

    /** Asks the [models]. */
    private inner class ModelChooser(private val target: Target?) : FriendChooser {
        /** The first one that has an answer */
        private var question: PartyQuestion? = null

        /** Only if the [question] is about the battle */
        private val PartyQuestion.title get() = target?.battle?.title?.takeIf { battle != null }

        override fun tabs(good: List<SupportClass>): List<SupportClass>? {
            for (next in questions(target)) {
                val asked = next.copy(goodClasses = good)
                val search = tryFor(asked.title) { models.lookFor(asked) } ?: continue
                asked.battle?.let { log("Next battle: ${asked.title} (${it.key})") }
                search.notes.forEach(::log)
                question = asked

                return search.tabs
            }

            return null
        }

        override fun chooseAtOnce(friends: List<StoryFriend>) = choose(friends, canLookOn = true)

        override fun choose(friends: List<StoryFriend>) = choose(friends, canLookOn = false)

        private fun choose(friends: List<StoryFriend>, canLookOn: Boolean): StoryFriend? {
            val asked = question?.copy(friends = friends, canLookOn = canLookOn) ?: return null
            if (asked.battle != null) this@StoryParties.friends = friends
            val answer = tryFor(asked.title) { models.party(asked, costs) } ?: return null
            if (asked.battle != null && canLookOn) log("Found somebody as good as that")
            answer.notes.forEach(::log)
            choice = Choice(asked.title, asked, answer)

            return answer.friend
        }

        override fun forget() {
            if (question?.battle != null) {
                log("The friend who was chosen is not in the list any more, so the party of before goes")
            }
            choice = null
        }
    }

    private fun nameOf(servant: Int) = accounts.catalog.servants[servant]?.name ?: "No.$servant"

    /** @param title of the battle. `null` = it isn't about one, and then it is no problem that nobody has an answer */
    private fun <T> tryFor(title: String?, ask: () -> T) = try {
        ask()
    } catch (e: NoAnswerException) {
        if (title != null) {
            log("No party was chosen for $title: ${e.message}")
        } else {
            logOnce("Nobody to look for: ${e.message}")
        }
        null
    }

    /** What to be ready for */
    private fun target(): Target? {
        if (!isOn) return null
        val target = other ?: quest?.hardest?.let(::target) ?: return null
        if (accounts.account().servants.isEmpty()) {
            logOnce("No party can be chosen before the account was read")
            return null
        }

        return target
    }

    private fun target(battle: StoryBattle): Target? {
        val known = decks.deckStories.battle(battle.key)
        if (known == null) logOnce("$battle is not known well enough to choose a party for it")

        return known?.let { Target(it, decks.deckStories.quest(it), isLimited = battle.limited) }
    }

    /** The one to be ready for. If it isn't certain which one comes, that is the hardest. */
    private val NextQuest.hardest get() = battles.maxByOrNull { it.totalHp }

    private val StoryBattle.totalHp
        get() = waves.sumOf { wave -> (wave.front.values + wave.reserve).sumOf { it.maxHp + it.breakBars.sum() } }

    // -- into the game ----------------------------------------------------------------------------

    /**
     * Brings the right party to the party screen before the battle.
     *
     * @param canGoBack whether there is a way back to the support list
     * @return whether to go back there, as the friend was chosen without knowing the party. Nothing else has happened then.
     * @throws ScreenLostException if the game shows something else afterwards, or doesn't show the party that the player has picked
     * @throws PartyTooSmallException if the party that stays can't start a quest
     */
    fun put(canGoBack: Boolean = false): Boolean {
        inGame = null
        if (isOn && !isDone) {
            // Without members the party stays
            val chosen = choice?.takeUnless { it.answer.members.isEmpty() }
            when {
                chosen != null -> put(chosen)
                target()?.isLimited == true -> showLimited()
                look(canGoBack) -> return true
            }
        }
        isDone = true
        isOpened = false
        // The next battle is another one
        started = quest?.hardest
        quest = null
        other = null
        choice = null

        return false
    }

    /** The game may not let these go, and its party screen can look different. */
    private fun showLimited() {
        val number = (pick as? PartyPick.Own)?.number ?: return
        try {
            walk.show(number)
        } catch (e: ScreenLostException) {
            log("This battle only allows certain servants, so the party of the game goes: ${e.message}")
        }
    }

    /**
     * Shows the party that goes as it is, and looks who is in it.
     *
     * @return whether the friend has to be chosen again, for the party that is really there
     * @throws PartyTooSmallException if it can't start a quest
     */
    private fun look(canGoBack: Boolean): Boolean {
        val number = ownNumber
        // The models may have left another party than the one that was seen last
        val asked = choice?.question?.takeIf { it.mayChange }
        val before = if (asked != null) asked.current else known(number)
        tell(if (before == null) PartyNews.Looking(number) else PartyNews.Fixed(number, choice?.answer?.win))
        if (number != null) show(number)

        val name = number?.let { "Party $it" } ?: "The party of the game"
        val members = before?.members.orEmpty()
        // `null` if it is the same as before, or if nothing can be seen
        val there = if (before?.isComplete == true) check.insteadOf(members, members) else check.settled()
        val now = there?.run { support?.let { party.seen(it, accounts.account(), members) } }
        // Somebody who isn't recognised this time is no news
        val isSame = before != null &&
            (now == null || now == before || (!now.isComplete && members.containsAll(now.members)))
        if (number == prefs.recommendedParty) noteRecognised(isSame)
        val party = if (isSame) before else now ?: SeenParty.UNKNOWN
        leave(party, number)
        if (isSame) {
            log("$name goes as it is")
            return false
        }
        seen[number] = party
        if (asked != null) isLeft = true
        if (number != null) accounts.setOwnParty(number, party)
        log(
            "$name was seen: ${party.members.joinToString { nameOf(it.servant) }}" +
                if (party.isComplete) "" else ", and somebody who is not known",
        )
        if (canGoBack) choice = null

        return canGoBack
    }

    /**
     * After the [check] has looked at the recommended party
     *
     * @param isSame whether it is the expected one. Then whoever isn't recognised this time is still there
     */
    private fun noteRecognised(isSame: Boolean) {
        val (party, support) = lastLook?.run { party to (support ?: return) } ?: return
        val there = (party - support).values.mapNotNull { it?.servant }.toSet()
        inRecommended = if (isSame) inRecommended + there else there
    }

    /** This party goes. @throws PartyTooSmallException if it can't start a quest */
    private fun leave(party: SeenParty, number: Int?) {
        if (!party.isComplete) return
        if (party.front < FRONT_LINE - 1) throw PartyTooSmallException(number)
        inGame = party.members
    }

    private fun show(number: Int) = try {
        walk.show(number)
    } catch (e: ScreenLostException) {
        // Nobody has asked for this one. But a party that the player has picked is not replaced by another one.
        if (pick is PartyPick.Own) throw e
        log("The party of the game goes: ${e.message}")
    }

    private fun tell(news: PartyNews) {
        button.status = button.status?.copy(party = news)
    }

    private fun put(chosen: Choice) {
        var plan = chosen.answer
        // From now on it is only about the party
        var question = chosen.question.copy(friends = listOf(plan.friend), canLookOn = false)
        val party = prefs.recommendedParty
        tell(plan.news(party, question))
        var before: Int? = null
        try {
            before = walk.number()
            walk.show(party)
            walk.bringSupportToFront(party)
            val account = accounts.account()
            val known = account.storyParty
            val there = check.insteadOf(plan.members, known, account.mixedCraftEssences)
            noteRecognised(isSame = there == null)
            if (there == null) {
                log("Party $party is the right one already")
                hasPut(plan.members)
                return
            }
            // Only what is in the game is a reason not to change it, whatever was put in before
            val changed = there.support?.takeUnless { question.wasLost }
                ?.let { there.party.changedFrom(known, it, account) }
            if (changed != null && (changed.isNotEmpty() || plan.keeps(question))) {
                log("Somebody has changed party $party, so that one counts as the party of now")
                val current = changed.asSeen()
                question = question.copy(account = accountToChange(), current = current)
                val new = tryFor(chosen.title) { models.party(question, costs) }
                if (new != null) {
                    // The others are about the friend
                    new.notes.lastOrNull()?.let(::log)
                    if (new.members.isEmpty()) {
                        tell(PartyNews.Fixed(party, new.win))
                        val left = there.party.seen(there.support, account, known)
                        leave(left, party)
                        seen[ownNumber] = left
                        isLeft = true
                        return
                    }
                    tell(new.news(party, question))
                    if (new.keeps(question)) {
                        hasPut(new.members)
                        return
                    }
                    plan = new
                }
            }
            log("Putting the chosen party into party $party: ${plan.members.joinToString { "No.${it.servant}" }}")
            var put = plan.members
            var tries = 0
            while (true) {
                val chosenNow = plan
                try {
                    walk.putHere(party, known, account.mixedCraftEssences) { limit ->
                        members(question, chosenNow, limit).also {
                            put =
                                it
                        }
                    }
                    break
                } catch (e: PartyException) {
                    if (e.problem != PartyProblem.NotInList || ++tries > OTHER_PARTIES) throw e
                    leaveOut(e)
                    val other = tryFor(chosen.title) { models.party(question.copy(account = accountToChange()), costs) }
                    plan = other?.takeIf { it.members.isNotEmpty() } ?: throw e
                    log("Another party instead: ${plan.members.joinToString { "No.${it.servant}" }}")
                    tell(plan.news(party, question))
                }
            }
            inRecommended = put.map { it.servant }.toSet()
            hasPut(put)
        } catch (e: PartyException) {
            keep(before ?: party, e)
        } catch (e: ScreenLostException) {
            keep(before ?: party, e)
        }
    }

    private fun hasPut(members: List<PartyMember>) {
        accounts.setStoryParty(prefs.recommendedParty, members)
        seen[prefs.recommendedParty] = SeenParty.put(members)
        inGame = members
        isLeft = false
        chooseMysticCode()
    }

    /**
     * Puts on the best Mystic Code that the account has. The party is right already, so if this doesn't work, it goes with the one
     * that it has.
     */
    private fun chooseMysticCode() {
        if (!prefs.storyMysticCodes) return
        var isTouched = false
        val wear = { key: String ->
            isTouched = true
            scanner.equipment.wear(key)
        }
        try {
            MysticCodeChoice(accounts, wear, ::log).wearBest(finder.mysticCode(hud.screenshot()))
            // It takes seconds to be sure that there is nothing to save
            if (isTouched) walk.save(prefs.recommendedParty)
        } catch (e: ScreenLostException) {
            log("The Mystic Code was not changed: ${e.message}")
        }
    }

    /**
     * Whether these [PartyAnswer.members] are those who would go anyway. Levels are left out: somebody may have been
     * raised since the party was put in.
     */
    private fun PartyAnswer.keeps(question: PartyQuestion): Boolean {
        fun List<PartyMember>.cards() = map { Triple(it.servant, it.craftEssence, it.isFull) }

        return !question.wasLost && members.cards() == question.current?.members?.cards()
    }

    private fun PartyAnswer.news(number: Int, question: PartyQuestion) = if (keeps(question)) {
        win?.let { PartyNews.Kept(number, it) } ?: PartyNews.Fixed(number, win = null)
    } else {
        PartyNews.Changed(number, winNow, win)
    }

    /** Whoever is not in the list of the game is not offered again in this run. */
    private fun leaveOut(problem: PartyException) {
        val number = problem.number ?: return
        val account = accounts.account()
        if (problem.isCraftEssence) {
            absentCraftEssences += number
        } else {
            account.servants.find { it.number == number }?.let(missing::note)
            inRecommended -= number
        }
        val name = if (problem.isCraftEssence) accounts.catalog.craftEssences[number]?.name else nameOf(number)
        log("${name ?: "No.$number"}: 게임 목록에서 찾지 못해 빼고 다시 고름")
    }

    /** The one from before goes, if the party screen is still there. */
    private fun keep(party: Int, reason: Exception) {
        log("The chosen party was not put in, so the one of before goes: ${reason.message}")
        walk.show(party)
        val wanted = prefs.recommendedParty
        tell(if (party == wanted) PartyNews.Fixed(party, win = null) else PartyNews.Instead(party, wanted))
    }

    /** @param limit what the game allows. It grows with the level of the Master */
    private fun members(question: PartyQuestion, plan: PartyAnswer, limit: Int): List<PartyMember> {
        if (limit == accounts.account().partyLimit) return plan.members
        accounts.setPartyLimit(limit)
        val new = try {
            models.party(question.copy(account = accountToChange()), costs)
        } catch (_: NoAnswerException) {
            null
        }

        return new?.members?.ifEmpty { null } ?: throw PartyException(PartyProblem.TooExpensive)
    }

    private val said = mutableSetOf<String>()

    /** What is found out again and again on the way to one battle */
    private fun logOnce(text: String) {
        if (said.add(text)) log(text)
    }

    private fun log(text: String) = talk.say(text)

    private companion object {
        const val FRONT_LINE = 3

        /** How often another party is chosen if somebody is not in the list. Each search takes up to two minutes. */
        const val OTHER_PARTIES = 2
    }
}
