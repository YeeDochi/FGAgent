package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.entrypoints.isInSupport
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.AccountWalk
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuestReader
import io.github.fate_grand_automata.scripts.fgagent.account.DailyWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseWalk
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackGame
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackRules
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthAdvice
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthFacts
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthPlanner
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/** Does in the game what [Comeback] decides after a lost battle of the story. */
@ScriptScope
class StoryComeback @Inject constructor(
    api: IFgoAutomataApi,
    private val screen: LiveMenuScreen,
    private val accounts: AccountFiles,
    private val scanner: AccountScanner,
    private val decks: DeckFiles,
    private val parties: StoryParties,
    private val menu: StoryMenu,
    private val button: RunButton,
) : IFgoAutomataApi by api,
    ComebackGame {
    private val comeback by lazy { Comeback(ComebackRules(prefs.storyMaxDefeats, prefs.storyRaises), this) }
    private val withdrawal by lazy {
        WithdrawWalk(screen, images[Images.Withdraw].pixels()) { useSameSnapIn { isLeft() } }
    }
    private val dailyQuests by lazy { DailyQuestReader(images.loadPictures("daily").pixels()) }

    /** Whether the game is away from the maps and quest lists of the story */
    private var isInMenus = false

    /** Whether the way to the next try is not over yet. Every screen of the menus then belongs to [prepare]. */
    val isUnderway get() = comeback.isUnderway

    val report get() = with(comeback) { AiScript.Comebacks(defeats, raised.size, farmed) }

    /** @param seen the battle, by its enemies. See [Comeback.onDefeat] */
    fun onDefeat(seen: StoryBattle?): Comeback.End? {
        // This was a daily quest
        if (isUnderway) return comeback.onDefeat(null)
        isInMenus = false

        val battle = (seen ?: parties.started)?.takeIf(::canComeBack)?.key
        battle?.let(parties::onLost)

        return comeback.onDefeat(battle)
    }

    /** See [Comeback.prepare]. */
    fun prepare(): Comeback.End? {
        // It would cover cards of the lists, and the button for their size
        button.isAside = true

        return try {
            comeback.prepare()
        } finally {
            button.isAside = false
        }
    }

    private fun canComeBack(battle: StoryBattle): Boolean {
        val why = when {
            !parties.isOn -> "the party is not chosen automatically, so raising somebody may not change it"
            battle.limited -> "this battle only allows certain servants"
            decks.deckStories.battle(battle.key) == null -> "this battle is not known well enough"
            accounts.account().servants.isEmpty() -> "the account was not read yet"
            else -> return true
        }
        log("$battle was lost, and the screen is left to you: $why")

        return false
    }

    // -- the game ---------------------------------------------------------------------------------

    override fun withdraw() = withdrawal.leave()

    /** All of these are looked for again before anything is done with them. */
    private fun isLeft() = images[Images.Menu] in locations.menuScreenRegion ||
        images[Images.NoticeClose] in locations.noticeCloseRegion ||
        locations.menuStorySkipRegion.exists(images[Images.StorySkip], similarity = 0.7)

    override fun advise(battle: String, losses: Int): GrowthAdvice {
        val quest = decks.deckStories.run { quest(requireNotNull(battle(battle))) }
        val account = accounts.account()

        return decks.openDeckNet().use { net ->
            decks.openGrowthNet().use { growth ->
                GrowthPlanner(decks.deckBook, net, growth)
                    .advise(account, quest, GrowthFacts(losses = losses), account.partyLimit?.let(parties::costLimit))
            }
        }
    }

    override fun level(servant: Int) = accounts.account().servants.find { it.number == servant }?.level ?: 1

    override fun raise(servant: Int, level: Int): Boolean {
        toMenus()
        val isDone = RaiseWalk(screen, scanner.readers).raise(servant, level)
        scanner.readChanges()
        readQp()

        return isDone
    }

    override fun readServants() {
        toMenus()
        scanner.read(AccountPart.Servants, AccountWalk::servants)
    }

    override fun readQp() {
        toMenus()
        scanner.read(AccountPart.Items, AccountWalk::items)
    }

    override fun openDaily(kind: DailyQuest.Kind, level: Int): DailyQuest? {
        toMenus()

        return DailyWalk(screen, scanner.readers.menus, dailyQuests) {
            useSameSnapIn { isQuestOpen() }
        }.open(kind, level)
    }

    /** Or what the game shows instead: there is too little AP, or no space for new cards. */
    private fun isQuestOpen() = isInSupport() || images[Images.Stamina] in locations.staminaScreenRegion ||
        images[Images.InventoryFull] in locations.inventoryFullRegion

    override fun toStory() {
        if (isInMenus) TerminalWalk(screen, scanner.readers.menus).open()
        isInMenus = false
    }

    /** To the Terminal, from where the walks know their way */
    private fun toMenus() {
        if (isInMenus) return
        repeat(TERMINAL_LOOKS) {
            if (scanner.readers.menus.find(screen.look(), MenuMark.TitleTerminal) != null) {
                isInMenus = true
                return
            }
            menu.goBack()
            2.seconds.wait()
        }

        throw ScreenLostException("The Terminal was not reached")
    }

    override fun log(text: String) = messages.log(ScriptLog.FgAgent(text))

    private companion object {
        const val TERMINAL_LOOKS = 20
    }
}
