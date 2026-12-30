package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.RaiseGame
import io.github.fate_grand_automata.scripts.fgagent.growth.Raising
import io.github.fate_grand_automata.scripts.fgagent.growth.RaisingGame
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Raises the servants whom the model chooses: levels, ascensions and skills, and farms what is missing for that. See [Raising].
 * When nothing more can be done, it goes on like [AiFreeQuests] with the free quests that still have Saint Quartz.
 */
@ScriptScope
class AiRaise @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    private val help: QuestHelp,
    hunt: FreeQuestHunt,
    round: RaiseRound,
    private val notes: QuestNotes,
) : AiQuestHunt(exitManager, api, parts, help, hunt) {
    private val raising = Raising(round)

    /** Of the battles, how many were told to [raising] */
    private var counted = 0

    override val maxDefeats = 3
    override val comebacks get() = Comebacks(raises = raising.raised, dailyQuests = raising.farmed)

    override fun none() = ExitReason.NoFreeQuest

    override fun openNext(): ExitReason? {
        count()

        return if (raising.openNext()) null else super.openNext()
    }

    override fun onRepeat() {
        count()
        if (!isOver && raising.isSameNext) {
            notes.again()
            tap(images[Images.Repeat], locations.continueRegion)
            2.seconds.wait()
        } else {
            super.onRepeat()
        }
    }

    /** Not every end of a battle is on the screen for long enough, so all count that were not lost. */
    private fun count() {
        if (battles > counted) raising.onWon()
        counted = battles
    }

    override fun onDefeat(): ExitReason? {
        counted = battles
        if (!raising.isUnderway) return super.onDefeat()
        help.withdraw()
        raising.onLost()

        return null
    }

    override fun onRefused(): ExitReason? {
        if (!raising.isUnderway) return super.onRefused()
        log("The game does not start this quest with the party")
        help.leaveParty()
        raising.onLost()

        return null
    }

    override fun activity(screen: Screen) =
        if (screen == Screen.Menu && !isOver && !raising.isOver) RunActivity.Raising else super.activity(screen)
}

/** What [AiRaise] does in the menus of the game */
@ScriptScope
class RaiseRound @Inject constructor(
    private val comeback: StoryComeback,
    private val missions: MissionRound,
    private val accounts: AccountFiles,
    private val files: AiFiles,
    private val decks: DeckFiles,
) : RaisingGame,
    RaiseGame by comeback {
    override fun quests() = files.missions.run { book.daily + atlas.quests(missions.chapters) }

    /** What was read before is good enough: if it is out of date, that shows when somebody is raised, and it is read again. */
    override fun readAccount() {
        val known = accounts.account().readAt
        if (AccountPart.Servants !in known) readChanges()
        if (AccountPart.Items !in known) readItems()
    }

    /** Where the story is in its chapter is not known. What the account wins already is passed over anyway. */
    override fun goals(): List<String> {
        val newest = missions.chapters.maxOrNull() ?: return emptyList()
        val wars = decks.deckStories.wars.sortedBy { it.id }

        return listOfNotNull(wars.find { it.id == newest }, wars.find { it.id > newest })
            .flatMap { it.battles }
            .filter { !it.restricted }
            .map { it.key }
    }

    override fun ask(battle: String, ahead: Ahead) = comeback.ask(battle, ahead)
    override fun open(quest: FarmQuest) = missions.open(quest)
}
