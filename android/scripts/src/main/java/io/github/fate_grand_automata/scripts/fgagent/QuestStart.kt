package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.isInSupport
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.tap
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * What is behind the window of [isAskedToStart] shines through it, and the words stand out less if that is bright. Over a bright
 * servant they have 0.75, and other screens reach 0.22.
 */
internal const val MIN_START_QUESTION = 0.5

/** Whether the game asks if a quest should start. It uses other words if the quest has no battle. */
internal fun HarnessApi.isAskedToStart() = listOf(Marks.StartQuestion, Marks.StartSceneQuestion).any {
    places.startQuestionRegion.exists(pictures[it], similarity = MIN_START_QUESTION)
}

/** Whether the game may put together the party. Nobody has seen the title of this question on the Japanese server. */
internal fun HarnessApi.isAskedForAutoParty(): Boolean {
    fun isThere(mark: Marks, region: Region) =
        (prefs.gameServer is GameServer.Kr || pictures.has(mark)) && pictures[mark] in region

    return isThere(Marks.AutoParty, places.autoPartyRegion) || isThere(Marks.AutoPartyYes, places.autoPartyYesRegion)
}

/**
 * The screens between choosing a quest and its battle: picks a support, reads the party and starts. If the next battle is known,
 * the party model chooses both the support and the party.
 */
@ScriptScope
class QuestStart @Inject constructor(
    api: HarnessApi,
    private val hud: BattleHudReader,
    private val list: LiveSupportList,
    private val files: AiFiles,
    private val finder: PartyFinder,
    private val parties: StoryParties,
    private val accounts: AccountFiles,
    private val screen: LiveMenuScreen,
) : HarnessApi by api {
    /** Who was picked last. `null` if they could not be read */
    var support: Support? = null
        private set

    /** Whether the way to the party screen went over the support list, and whether it went back there once */
    private var cameFromSupports = false
    private var hasGoneBack = false

    /** Whether the quest only takes certain servants, and whether the game was told to put together the party for it */
    private var isLimited = false
    private var isFilled = false

    fun isSupportList() = isInSupport() || isGuestWanted()

    /**
     * The first time that the story lends a servant, the game darkens everybody else and waits for a tap on that one, who is the
     * first of the list. Seen in Fuyuki. The dark list looks less like the usual one: 0.76 to 0.80
     */
    private fun isGuestWanted() = pictures[Marks.TouchHere] in places.touchGuestRegion &&
        locations.support.screenCheckRegion.exists(images[Images.SupportScreen], similarity = MIN_DARK_LIST)

    fun isParty() = startButtons in places.startQuestRegion

    /** What this quest wants of the party. That comes a moment later than the party. */
    private fun hasWindow() = knows(Marks.NoticeClose) && useSameSnapIn {
        pictures[Marks.NoticeClose] in places.rulesCloseRegion ||
            isAskedForAutoParty()
    }

    private fun knows(mark: Marks) = prefs.gameServer is GameServer.Kr || pictures.has(mark)

    /** After a scene that comes before the party is chosen, the button only starts the battle. There is only a Korean sample. */
    private val startButtons
        get() = listOf(images[Images.StartQuest], pictures[Marks.StartQuestSmall]) +
            listOfNotNull(Marks.StartBattle.takeIf(::knows)?.let { pictures[it] })

    /** @return `false` if there is nobody to pick */
    fun pickSupport(): Boolean {
        val isUnseen = !hasGoneBack && parties.isUnseen()
        if (isUnseen) {
            log(
                "Nobody has seen the party yet, so this looks at it first and chooses a friend for it after that",
            )
        }
        cameFromSupports = true
        isLimited = false
        isFilled = false
        if (isGuestWanted()) {
            log("The game wants its guest to come along")
            support = null
            locations.support.firstSupportClick.click()
            waitWhile { isSupportList() }
            return true
        }
        repeat(REFRESHES + 1) { i ->
            if (i > 0) list.refresh()

            val picker = SupportPicker(list, if (isUnseen) null else parties.chooser())
            val picked = if (isUnseen) picker.pickAnybody() else picker.pick()
            support = picked
            if (picked != null) {
                log("Support: $picked")
                picked.place.click()
                waitWhile { isSupportList() }
                return true
            }
            if (list.open(SupportClass.All)) {
                log("No support can be read, so this takes the first one")
                locations.support.firstSupportClick.click()
                waitWhile { isSupportList() }
                return true
            }
        }

        return false
    }

    /** The game puts together a party of its own. */
    fun leaveToGame() = parties.leaveToGame()

    /**
     * @return [setup] with the party that the party screen shows. `null` if a window came up over it, or if it went back to the support
     * list to choose a friend for this party
     */
    fun start(setup: BattleSetup): BattleSetup? {
        repeat(WINDOW_LOOKS) {
            if (hasWindow()) return null
            500.milliseconds.wait()
        }
        // After a scene, the way back leaves the quest
        val canGoBack = cameFromSupports && !hasGoneBack &&
            !(knows(Marks.StartBattle) && pictures[Marks.StartBattle] in places.startQuestRegion)
        // Afterwards it is about the next quest
        isLimited = isLimited || parties.isLimited
        if (parties.put(canGoBack)) {
            goBack()
            return null
        }
        val picked = support
        val seen = readParty(setup)
        if (hasWindow()) {
            support = picked
            return null
        }
        log(
            "Party: ${seen.party.joinToString {
                files.tables.find(it)?.name ?: it
            }}, Craft Essences: ${seen.ces.joinToString { it.ifEmpty { "-" } }}, " +
                "Mystic Code: ${seen.mysticCode.ifEmpty { "-" }}",
        )
        log(
            "Levels: ${seen.party.indices.joinToString {
                "${seen.skillLevels[it].joinToString("/")} NP ${seen.npLevels[it]}"
            }}",
        )
        log(
            "Lv, HP, ATK (0 = not read): ${seen.party.indices.joinToString {
                "${seen.levels.getOrElse(it) { 0 }} ${seen.hp.getOrElse(it) { 0 }}/${seen.atk.getOrElse(it) { 0 }}"
            }}",
        )
        if (fillByGame(seen)) {
            support = picked
            return null
        }
        finder.remember(seen)

        cameFromSupports = false
        hasGoneBack = false
        // If it is gone, the next look says what to do
        places.startQuestRegion.find(startButtons)?.region?.click()
        waitWhile { isParty() }
        if (!useSameSnapIn { isParty() }) {
            isLimited = false
            isFilled = false
        }

        return seen
    }

    /**
     * A quest with a place for a certain servant has a party of its own, and that is empty at first. The game offers to fill it only
     * the first time, but there is a button for it. The own parties stay as they are: none of them has only the friend.
     *
     * @return whether the game was told to do so
     */
    private fun fillByGame(party: BattleSetup): Boolean {
        if (!isLimited || isFilled || party.hp.count { it > 0 } > 1 || !knows(Marks.AutoPartyButton)) return false
        val button = places.autoPartyButtonRegion.find(pictures[Marks.AutoPartyButton]) ?: return false

        log("Nobody is in the party of this quest yet, so the game puts it together")
        isFilled = true
        parties.leaveToGame()
        button.region.click()
        1.seconds.wait()

        return true
    }

    /** To the support list. That costs nothing, as the quest has not started yet. */
    private fun goBack() {
        support = null
        hasGoneBack = true
        screen.tap(QuestHelp.BACK)
        for (look in 1..BACK_LOOKS) {
            500.milliseconds.wait()
            if (useSameSnapIn { isSupportList() }) return
            // On the support list, the same button leaves the quest
            if (look % BACK_TAPS_EVERY == 0 && useSameSnapIn { isParty() }) screen.tap(QuestHelp.BACK)
        }

        throw ScreenLostException("The support list did not open again")
    }

    private fun readParty(setup: BattleSetup): BattleSetup {
        val picked = support?.servant
        support = null
        val levels = mutableMapOf<Int, ServantLevels>()
        var member: Int? = null
        var cards: PartyCards? = null
        for (i in 0 until LOOKS) {
            // The bars show something else every two seconds. The waits differ, in case one of them has the same rhythm.
            if (i > 0) (if (i % 2 == 0) BETWEEN_LOOKS / 2 else BETWEEN_LOOKS).wait()

            val screen = hud.screenshot()
            val party = finder.partyScreen.read(screen, locations.scriptArea.center.x)
            member = member ?: party.supportMember
            party.memberLevels.forEach { (i, seen) -> levels[i] = seen.orElse(levels[i]) }
            // Looking for somebody new takes a while, and the screen may have been moving
            if (i < CARD_LOOKS && cards?.members.orEmpty().none { it.servant != null }) {
                cards = finder.onPartyScreen(screen, party.places).orElse(cards)
            }
            // The account knows the own ones, and only those of the friend have to be read
            fun isKnown(place: Int) = levels[place]?.isComplete == true ||
                (
                    member != null && place != member &&
                        cards?.members?.getOrNull(place)?.let(::ownLevels)?.isComplete == true
                    )
            // Level, HP and ATK are always there, so if they can't be read twice, another look doesn't help
            val hasNumbers = i > 0 || party.places.indices.all { finder.partyScreen.hasNumbers(levels[it]) }
            if (party.places.isNotEmpty() && hasNumbers && party.places.indices.all(::isKnown)) break
        }

        val seen = cards ?: PartyCards(emptyList(), null)
        val members = seen.members.mapIndexed { i, it ->
            // Their portrait in the support list was smaller, but nobody else can be here. The one of the setup may be: it is
            // another support in almost every battle.
            if (i == member) {
                it.copy(servant = it.servant ?: picked?.id?.toString() ?: BattlePlan.UNKNOWN)
            } else {
                it
            }
        }

        if (member != null) {
            for (i in members.indices - member) {
                val own = ownLevels(members[i]) ?: continue
                levels[i] = levels[i]?.orElse(own) ?: own
            }
        }

        return setup.with(seen.copy(members = members), levels, files.tables)
    }

    /** For bars that were never there to read: a new account doesn't have level 10 anywhere. */
    private fun ownLevels(member: PartyCards.Member) =
        member.servant?.let(files.tables::find)?.let { accounts.account().levels(it.collectionNo) }

    /** So that the next tap doesn't land on a screen that is about to close */
    private fun waitWhile(isShown: () -> Boolean) {
        1.seconds.wait()
        val start = TimeSource.Monotonic.markNow()
        while (start.elapsedNow() < CLOSING_TIMEOUT && useSameSnapIn { isShown() }) 300.milliseconds.wait()
    }

    private fun log(text: String) = talk.say(text)

    private companion object {
        /** How often to ask for other supports if there are none */
        const val REFRESHES = 3

        const val MIN_DARK_LIST = 0.7
        const val BACK_LOOKS = 40
        const val BACK_TAPS_EVERY = 12
        const val WINDOW_LOOKS = 3
        const val LOOKS = 5
        const val CARD_LOOKS = 2
        val BETWEEN_LOOKS = 1100.milliseconds
        val CLOSING_TIMEOUT = 10.seconds
    }
}
