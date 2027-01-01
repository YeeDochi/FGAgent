package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.Revival
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.AccountWalk
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuestReader
import io.github.fate_grand_automata.scripts.fgagent.account.DailyWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseButtons
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseWalk
import io.github.fate_grand_automata.scripts.fgagent.account.ReviveWalk
import io.github.fate_grand_automata.scripts.fgagent.account.ScanException
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.account.SummonReader
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalk
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackGame
import io.github.fate_grand_automata.scripts.fgagent.growth.ComebackRules
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.fgagent.growth.Raising
import io.github.fate_grand_automata.scripts.fgagent.growth.RevivalGame
import io.github.fate_grand_automata.scripts.fgagent.growth.Revivals
import io.github.fate_grand_automata.scripts.fgagent.growth.ascensionsDone
import io.github.fate_grand_automata.scripts.fgagent.growth.naturalLevelOf
import io.github.fate_grand_automata.scripts.fgagent.growth.withAscension
import io.github.fate_grand_automata.scripts.fgagent.growth.withLevelRaised
import io.github.fate_grand_automata.scripts.fgagent.growth.withSkillRaised
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/** What [Comeback] does in the game after a battle of the story. The [models] say what that should be. */
@ScriptScope
class StoryComeback @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val accounts: AccountFiles,
    private val scanner: AccountScanner,
    private val decks: DeckFiles,
    private val parties: StoryParties,
    private val menu: StoryMenu,
    private val help: QuestHelp,
    private val notes: QuestNotes,
    private val models: CheckedModels,
    private val missing: MissingServants,
) : HarnessApi by api,
    ComebackGame,
    RevivalGame {
    private val comeback by lazy { Comeback(rules(), this) }
    private val revivals = Revivals({ prefs.storyRevivals }, this)
    private val revival by lazy {
        val (button, question) = listOf(Marks.ReviveStone, Marks.ReviveQuestion).map { pictures[it].pixels() }
        ReviveWalk(screen, button, question)
    }

    /** What the battle looked like before it was lost */
    private var lastState: AiBattleState? = null
    private val withdrawal by lazy {
        WithdrawWalk(
            screen,
            images[Images.Withdraw].pixels(),
            // There is no such picture for the others
            if (MenuFont.isKnown(prefs.gameServer)) pictures[Marks.WithdrawQuestion].pixels() else null,
        ) { useSameSnapIn { isLeft() } }
    }

    /** From the missions, see [openSummons] */
    val rewards get() = help.rewards

    private val dailyQuests by lazy { DailyQuestReader(pictures.folder("daily").pixels()) }

    private val summons by lazy {
        val icon = images[Images.FriendSummon].pixels()
        val menus = scanner.readers.menus
        val items = scanner.readers.items
        val prices = items.withDigits(pictures.folder("price_digits").pixels())
        val reader = SummonReader(items, menus, pictures.folder("card_digits").pixels(), icon, prices)
        SummonWalk(screen, menus, reader) {
            useSameSnapIn { images[Images.Menu] in locations.menuScreenRegion }
        }
    }

    /** Whether the game is away from the maps and quest lists of the story */
    private var isInMenus = false

    /** A battle that was won, and how many turns that took. Nobody has asked yet whether to raise somebody after it. */
    private var won: Pair<String, Int>? = null

    /** Whether to call [grow] in the menus */
    val isGrowing get() = won != null && !isUnderway

    /** Whether the way to the next try is not over yet. Every screen of the menus then belongs to [prepare]. */
    val isUnderway get() = comeback.isUnderway

    val report get() = with(comeback) {
        AiScript.Comebacks(defeats, raised.size, farmed, summons, quartzSummons, revivals.count)
    }

    private fun rules() = ComebackRules(
        prefs.storyMaxDefeats,
        mayRaise = prefs.storyRaises,
        mayUseMaterials = prefs.storyMaterials,
        summons = listOfNotNull(
            SummonKind.FriendPoints.takeIf { prefs.storySummons },
            SummonKind.SaintQuartz.takeIf { prefs.storyQuartzSummons },
        ),
    )

    /**
     * Whether a battle that was just lost goes on for a Spirit Vein Stone. This also works where nobody may be raised.
     *
     * @param seen the battle, by its enemies. @param last what was known of it before the end
     */
    fun revives(seen: StoryBattle?, last: AiBattleState?): Boolean {
        // The stones are only for the story
        if (isUnderway) return false
        val battle = (seen ?: parties.started)?.key?.takeIf { decks.deckStories.battle(it) != null } ?: return false
        lastState = last

        if (!revivals.goesOn(battle)) return false
        comeback.onRevived(battle)
        parties.onLost(battle)

        return true
    }

    // The words are only known in Korean
    override fun canRevive() = prefs.gameServer is GameServer.Kr && revival.isOffered()

    override fun revive(onPaid: () -> Unit) = revival.revive(onPaid)

    override fun askRevival(battle: String, left: Int) = models.next(
        NextQuestion(
            missing.present(),
            decks.deckStories.run { quest(requireNotNull(battle(battle))) },
            wonIn = null,
            losses = comeback.lossesOf(battle) + 1,
            wasLost = true,
            parties.friends,
            prefs.storyRaises,
            prefs.storyMaterials,
            comeback.nextSummon(battle),
            revival = Revival(left, lastState),
            defeats = comeback.defeatsOf(battle) + 1,
            upcoming = decks.deckStories.after(battle),
        ),
    )

    /** @param seen the battle, by its enemies. See [Comeback.onDefeat] */
    fun onDefeat(seen: StoryBattle?): Comeback.End? {
        // This was a daily quest
        if (isUnderway) return comeback.onDefeat(null)
        isInMenus = false
        won = null

        val battle = (seen ?: parties.started)?.takeIf(::canComeBack)?.key
        battle?.let(parties::onLost)

        return comeback.onDefeat(battle)
    }

    /** @param battle `null` if it isn't known. @param turns that it took */
    fun onWin(battle: StoryBattle?, turns: Int) {
        won = battle?.takeIf { prefs.storyRaises && parties.isChosen && !it.limited }
            ?.takeIf { decks.deckStories.battle(it.key) != null && accounts.account().servants.isNotEmpty() }
            ?.let { it.key to turns }
    }

    /** See [Comeback.grow]. If it gets lost there, the story goes on from the Terminal. */
    fun grow() {
        val (battle, turns) = won ?: return
        won = null
        isInMenus = false
        try {
            comeback.grow(battle, turns)
        } catch (e: ScreenLostException) {
            giveUpGrowing(e)
        } catch (e: ScanException) {
            giveUpGrowing(e)
        }
    }

    private fun giveUpGrowing(reason: Exception) {
        log("Nobody was raised: ${reason.message}")
        comeback.stopGrowing()
        toStory()
    }

    /** See [Comeback.onNotBegun]. */
    fun onNotBegun() = comeback.onNotBegun()

    /** See [Comeback.prepare]. */
    fun prepare() = comeback.prepare()

    private fun canComeBack(battle: StoryBattle): Boolean {
        val why = when {
            !parties.isChosen -> "the party is not chosen automatically, so raising somebody may not change it"
            battle.limited -> "this battle only allows certain servants"
            decks.deckStories.battle(battle.key) == null -> "this battle is not known well enough"
            accounts.account().servants.isEmpty() -> "the account was not read yet"
            else -> return true
        }
        log("$battle was lost, and the screen is left to you: $why")

        return false
    }

    // -- the game ---------------------------------------------------------------------------------

    /** To be called before the account is read again, as that may correct it */
    private fun noteMissing(walk: RaiseWalk, servant: Int) {
        if (!walk.isMissing) return
        val owned = owned(servant) ?: return
        missing.note(owned)
        log("No.$servant Lv.${owned.level} is not in the list of the game, so this run goes on without")
    }

    override fun withdraw() = withdrawal.leave()

    /** All of these are looked for again before anything is done with them. */
    private fun isLeft() = images[Images.Menu] in locations.menuScreenRegion ||
        pictures[Marks.NoticeClose] in places.noticeCloseRegion ||
        locations.menuStorySkipRegion.exists(images[Images.StorySkip], similarity = 0.7)

    override fun ask(
        battle: String,
        wonIn: Int?,
        losses: Int,
        mayRaise: Boolean,
        mayUseMaterials: Boolean,
        summon: SummonKind?,
        banners: List<List<Int>>?,
    ) = models.next(
        NextQuestion(
            // Nobody is raised by the answer about banners, and Saint Quartz must not go for somebody who is only hidden
            if (banners == null) missing.present() else accounts.account(),
            decks.deckStories.run { quest(requireNotNull(battle(battle))) },
            wonIn,
            losses,
            parties.wasLost(battle),
            parties.friends,
            mayRaise,
            mayUseMaterials,
            summon,
            banners,
            defeats = comeback.defeatsOf(battle),
            upcoming = decks.deckStories.after(battle),
        ),
    )

    /** Before the battle is tried, see [Raising] */
    fun ask(battle: String, ahead: Ahead) = models.next(
        NextQuestion(
            missing.present(),
            decks.deckStories.run { quest(requireNotNull(battle(battle))) },
            wonIn = null,
            losses = 0,
            wasLost = false,
            friends = emptyList(),
            mayRaise = true,
            mayUseMaterials = true,
            ahead = ahead,
            upcoming = decks.deckStories.after(battle),
        ),
    )

    override fun level(servant: Int) = owned(servant)?.level ?: 1

    override fun raise(servant: Int, level: Int): Boolean {
        toMenus()
        val walk = raiseWalk()
        val isDone = walk.raise(servant, level)
        noteMissing(walk, servant)
        val now = if (isDone) raised(walk, servant, level) else null
        if (now != null) {
            accounts.save(accounts.account().withLevelRaised(servant, now.first, now.second))
        } else {
            readChanges()
            readItems()
        }

        return isDone
    }

    /** `null` if the account has to be read to know what became of it */
    private fun raised(walk: RaiseWalk, servant: Int, level: Int) = try {
        walk.raised(servant, level)
    } catch (e: ScreenLostException) {
        log("The new level of No.$servant was not seen: ${e.message}")
        null
    } catch (e: ScanException) {
        log("The new level of No.$servant was not seen: ${e.message}")
        null
    }

    override fun raiseSkill(servant: Int, level: Int, skill: Int): Boolean {
        val now = owned(servant)?.skills?.get(skill - 1) ?: return false
        val cost = decks.growthCosts.skill(servant, now) ?: return false
        toMenus()
        val walk = raiseWalk()
        val isDone = walk.raiseSkill(servant, level, skill, cost)
        noteMissing(walk, servant)
        if (!isDone) return false
        log("Raised skill $skill of No.$servant: $now -> ${now + 1}")
        accounts.save(accounts.account().withSkillRaised(servant, skill, cost))

        return true
    }

    override fun ascend(servant: Int, level: Int): Boolean {
        val natural = decks.deckBook.naturalLevelOf(servant) ?: return false
        val cap = owned(servant)?.maxLevel ?: return false
        val cost = decks.growthCosts.ascension(servant, ascensionsDone(natural, cap)) ?: return false
        toMenus()
        val walk = raiseWalk()
        val isDone = walk.ascend(servant, level, cost)
        noteMissing(walk, servant)
        if (!isDone) return false
        log("Ascended No.$servant")
        accounts.save(accounts.account().withAscension(servant, natural, cost))

        return true
    }

    private fun owned(servant: Int) = accounts.account().servants.find { it.number == servant }

    private fun raiseWalk() = RaiseWalk(
        screen,
        scanner.readers,
        RaiseButtons(okButtons(), images[Images.Close].pixels()),
        images[Images.Execute].pixels(),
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
        val walk = DailyWalk(screen, scanner.readers.menus, dailyQuests) { help.isQuestOpen() }

        return classes.ifEmpty { listOf(null) }.firstNotNullOfOrNull { walk.open(kind, level, it) }
            ?.also { notes.daily(it, walk.row) }
    }

    /** The missions give Saint Quartz and fragments of it. */
    override fun openSummons(kind: SummonKind) {
        toMenus()
        if (kind == SummonKind.SaintQuartz) help.receiveRewards(quartz = kind.cost)
        TerminalWalk(screen, scanner.readers.menus).open()
        summons.open()
    }

    override fun leaveSummons() = summons.leave()
    override fun tens() = summons.tens()
    override fun summonTens(times: Int, onSummon: () -> Unit) = summons.summonTens(times, onSummon)
    override fun quartz() = summons.quartz()
    override fun pickups() = summons.pickups()

    override fun summonEleven(pickup: List<Int>, onSummon: () -> Unit): Int? {
        check(prefs.storyQuartzSummons) { "The player has not allowed to use Saint Quartz" }

        return summons.summonEleven(pickup, onSummon) { prefs.storyQuartzSummons }
    }

    override fun toStory() {
        if (isInMenus) TerminalWalk(screen, scanner.readers.menus).open()
        isInMenus = false
    }

    /** To the Terminal, from where the walks know their way */
    private fun toMenus() {
        if (isInMenus) return
        repeat(TERMINAL_LOOKS) {
            val picture = screen.look()
            // If the map closes slowly, the second tap on the way back hits the button for the news, which is at the same place
            val news = scanner.readers.menus.find(picture, MenuMark.CloseNews)
            when {
                news != null -> screen.tap(news.x, news.y)

                scanner.readers.menus.find(picture, MenuMark.TitleTerminal) != null -> {
                    isInMenus = true
                    return
                }

                else -> menu.goBack()
            }
            2.seconds.wait()
        }

        throw ScreenLostException("The Terminal was not reached")
    }

    override fun log(text: String) = talk.say(text)

    private companion object {
        const val TERMINAL_LOOKS = 20
    }
}
