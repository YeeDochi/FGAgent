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
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseButtons
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseWalk
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.account.SummonReader
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalk
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackGame
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackRules
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthAdvice
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthFacts
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthPlanner
import io.github.fate_grand_automata.scripts.fgagent.growth.ascensionsDone
import io.github.fate_grand_automata.scripts.fgagent.growth.withAscension
import io.github.fate_grand_automata.scripts.fgagent.growth.withSkillRaised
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
    private val comeback by lazy { Comeback(rules(), this) }
    private val withdrawal by lazy {
        WithdrawWalk(screen, images[Images.Withdraw].pixels()) { useSameSnapIn { isLeft() } }
    }
    private val dailyQuests by lazy { DailyQuestReader(images.loadPictures("daily").pixels()) }

    private val summons by lazy {
        val icon = images[Images.FriendSummon].pixels()
        val reader = SummonReader(scanner.readers.items, images.loadPictures("card_digits").pixels(), icon)
        SummonWalk(screen, scanner.readers.menus, reader) {
            useSameSnapIn { images[Images.Menu] in locations.menuScreenRegion }
        }
    }

    /** Whether the game is away from the maps and quest lists of the story */
    private var isInMenus = false

    /** Whether the way to the next try is not over yet. Every screen of the menus then belongs to [prepare]. */
    val isUnderway get() = comeback.isUnderway

    val report get() = with(comeback) { AiScript.Comebacks(defeats, raised.size, farmed, summons, quartzSummons) }

    private fun rules(): ComebackRules {
        // These screens were not measured yet on longer ones
        val isKnown = !screen.stage.isWide
        if (!isKnown && (prefs.storyMaterials || prefs.storySummons || prefs.storyQuartzSummons)) {
            log("Skills, ascensions and summons only work on a screen of 16:9, so they are left out")
        }

        return ComebackRules(
            prefs.storyMaxDefeats,
            mayRaise = prefs.storyRaises,
            mayUseMaterials = isKnown && prefs.storyMaterials,
            summons = listOfNotNull(
                SummonKind.FriendPoints.takeIf { isKnown && prefs.storySummons },
                SummonKind.SaintQuartz.takeIf { isKnown && prefs.storyQuartzSummons },
            ),
        )
    }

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

    override fun advise(battle: String, losses: Int, mayUseMaterials: Boolean): GrowthAdvice {
        val account = accounts.account()
        val facts = GrowthFacts(losses, mayUseMaterials = mayUseMaterials)

        return plan { advise(account, quest(battle), facts, account.partyLimit?.let(parties::costLimit)) }
    }

    override fun ratePickups(battle: String, pickups: List<List<Int>>): Map<List<Int>, Double> {
        val account = accounts.account()

        return plan { ratePickups(account, quest(battle), pickups, account.partyLimit?.let(parties::costLimit)) }
    }

    private fun quest(battle: String) = decks.deckStories.run { quest(requireNotNull(battle(battle))) }

    private fun <T> plan(ask: GrowthPlanner.() -> T) = decks.openDeckNet().use { net ->
        decks.openGrowthNet().use { GrowthPlanner(decks.deckBook, decks.growthCosts, net, it).ask() }
    }

    override fun level(servant: Int) = owned(servant)?.level ?: 1

    override fun raise(servant: Int, level: Int): Boolean {
        toMenus()
        val isDone = raiseWalk().raise(servant, level)
        readChanges()
        readItems()

        return isDone
    }

    override fun raiseSkill(servant: Int, level: Int, skill: Int): Boolean {
        val now = owned(servant)?.skills?.get(skill - 1) ?: return false
        val cost = decks.growthCosts.skill(servant, now) ?: return false
        toMenus()
        if (!raiseWalk().raiseSkill(servant, level, skill, cost)) return false
        log("Raised skill $skill of No.$servant: $now -> ${now + 1}")
        accounts.save(accounts.account().withSkillRaised(servant, skill, cost))

        return true
    }

    override fun ascend(servant: Int, level: Int): Boolean {
        val natural = decks.deckBook.servant(servant, DeckGrowth(level = 1))
            ?.let { decks.deckBook.naturalLevel(it.rarity) } ?: return false
        val cap = owned(servant)?.maxLevel ?: return false
        val cost = decks.growthCosts.ascension(servant, ascensionsDone(natural, cap)) ?: return false
        toMenus()
        if (!raiseWalk().ascend(servant, level, cost)) return false
        log("Ascended No.$servant")
        accounts.save(accounts.account().withAscension(servant, natural, cost))

        return true
    }

    private fun owned(servant: Int) = accounts.account().servants.find { it.number == servant }

    private fun raiseWalk() = RaiseWalk(
        screen,
        scanner.readers,
        RaiseButtons(listOf(Images.OkKR, Images.Ok).map { images[it].pixels() }, images[Images.Close].pixels()),
    )

    override fun readChanges() {
        toMenus()
        scanner.readChanges()
    }

    override fun readEmbers() {
        toMenus()
        scanner.read(AccountPart.Servants, AccountWalk::embers)
    }

    override fun readItems() {
        toMenus()
        scanner.read(AccountPart.Items, AccountWalk::items)
    }

    override fun openDaily(kind: DailyQuest.Kind, level: Int, classes: List<String>): DailyQuest? {
        toMenus()
        val walk = DailyWalk(screen, scanner.readers.menus, dailyQuests) { useSameSnapIn { isQuestOpen() } }

        return classes.ifEmpty { listOf(null) }.firstNotNullOfOrNull { walk.open(kind, level, it) }
    }

    override fun openSummons() {
        toMenus()
        TerminalWalk(screen, scanner.readers.menus).open()
        summons.open()
    }

    override fun leaveSummons() = summons.leave()
    override fun tens() = summons.tens()
    override fun summonTens(times: Int) = summons.summonTens(times)
    override fun quartz() = summons.quartz()
    override fun pickups() = summons.pickups()

    override fun summonEleven(pickup: List<Int>): Int? {
        check(prefs.storyQuartzSummons) { "The player has not allowed to use Saint Quartz" }

        return summons.summonEleven(pickup)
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
