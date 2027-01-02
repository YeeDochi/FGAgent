package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.MissionRewards
import io.github.fate_grand_automata.scripts.fgagent.account.ScanException
import io.github.fate_grand_automata.scripts.fgagent.account.WeeklyMission
import io.github.fate_grand_automata.scripts.modules.ConnectionRetry
import io.github.fate_grand_automata.scripts.safety.RehearsalException
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import io.github.lib_automata.ScriptAbortException
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.minutes
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/** What all runs of the model need */
@ScriptScope
class AiParts @Inject constructor(
    val files: AiFiles,
    val models: CheckedModels,
    val game: LiveBattleGame,
    val caster: SkillCaster,
    val questStart: QuestStart,
    val party: PartyFinder,
    val connectionRetry: ConnectionRetry,
    val button: RunButton,
    val windows: WindowCloser,
    val loading: LoadingScreen,
    val battles: KnownBattles,
)

/**
 * A run in which the model plays. What this has in common for all of them: it picks supports, starts quests, plays battles and
 * skips talks. What to do on the other screens is up to the subclass.
 *
 * It never revives the party for Command Spells or Saint Quartz.
 *
 * @param screens those that are looked for. All others are waited for to go away.
 */
abstract class AiScript(
    exitManager: ExitManager,
    api: HarnessApi,
    private val parts: AiParts,
    private val screens: Set<Screen>,
) : EntryPoint(exitManager),
    HarnessApi by api {
    sealed class ExitReason(val cause: Exception? = null) {
        data object Won : ExitReason()
        data object Defeated : ExitReason()
        data object TooManyTurns : ExitReason()
        data object NoSupport : ExitReason()

        /** The party that the player has picked can't start a quest. @param number `null` = the one that the game shows */
        class PartyTooSmall(val number: Int?) : ExitReason()
        data object OutOfAp : ExitReason()
        data object InventoryFull : ExitReason()

        /** No quest of the story is marked as the next one */
        data object NoStoryQuest : ExitReason()

        /** The next quest is after the chapter with which the player wants to stop. @param chapter its name */
        class LastChapterDone(val chapter: String) : ExitReason()

        // After a defeat in the story: nothing that can be done now helps enough, the player has not allowed what would help,
        // embers were used but the level stays the same, or there is no daily quest to farm
        data object TooHard : ExitReason()
        data object RaisingNotAllowed : ExitReason()
        data object RaisingFailed : ExitReason()
        data object NoDailyQuest : ExitReason()

        /** Every free quest of the story that is open was cleared, or left out after a defeat. */
        data object NoFreeQuest : ExitReason()

        /**
         * No interlude or Rank Up Quest is open, except for those that were left out.
         *
         * @param leftOut how many: they were lost, or the game did not start them
         */
        class NoInterlude(val leftOut: Int) : ExitReason()

        /** One after the other */
        data object TooManyDefeats : ExitReason()

        // Of a quest that the player has chosen: it was cleared as often as it should be, the game does not offer it again, or there
        // is something that the player wants to see
        class Repeated(val times: Int) : ExitReason()
        data object NotRepeatable : ExitReason()
        data object NewCraftEssence : ExitReason()
        data object FirstReward : ExitReason()

        /**
         * @param givenUp what was not cleared as often as it should be, because it is not there today or too hard. `null` if there was nothing to do
         * @param weekly the weekly missions that are still open, as there is no quest for them here. `null` if they were left out
         */
        class DailyDone(val givenUp: Set<DailyQuest.Kind>?, val weekly: List<WeeklyMission>?) : ExitReason()

        /** Nothing was done. @param steps what it would have done in this turn, up to an Order Change */
        class Rehearsed(val steps: List<RehearsedStep>) : ExitReason()

        /** There was no turn to be seen for a rehearsal. */
        data object NotRehearsable : ExitReason()
        data object Abort : ExitReason()

        /** The party or the model can't be used */
        class NotReady(cause: Exception) : ExitReason(cause)
        class ScreenLost(cause: Exception) : ExitReason(cause)

        /** Something of the account could not be read after a servant was raised or a daily quest was won. */
        class Unreadable(cause: Exception) : ExitReason(cause)
        class Unexpected(cause: Exception) : ExitReason(cause)
    }

    /**
     * What was done after battles of the story: servants are also raised after those that were won, the rest is for lost ones.
     *
     * @param raises how often a servant got a higher level, a better skill or an ascension
     * @param summons how many times ten with Friend Points
     * @param quartzSummons how many times eleven with Saint Quartz
     * @param revivals how many Spirit Vein Stones were used to go on with a battle
     */
    data class Comebacks(
        val defeats: Int = 0,
        val raises: Int = 0,
        val dailyQuests: Int = 0,
        val summons: Int = 0,
        val quartzSummons: Int = 0,
        val revivals: Int = 0,
    )

    /**
     * @param wins battles that were won
     * @param turns of all battles
     * @param fallbackTurns turns in which the cards were not picked by the model
     * @param storyBattle the last one. `null` if it was another battle, or if it could not be told
     * @param apples that were eaten for AP
     * @param rewards of the master missions. `null` if it did not look for any
     */
    class ExitException(
        val reason: ExitReason,
        val wins: Int,
        val turns: Int,
        val fallbackTurns: Int,
        val storyBattle: StoryBattle?,
        val comebacks: Comebacks,
        val apples: Int = 0,
        val rewards: MissionRewards? = null,
    ) : Exception(reason.cause)

    /**
     * In the order in which they are looked for: dialogs come before the screens that stay visible behind them.
     *
     * @param maxVisits how often to deal with it in a row before giving up
     */
    enum class Screen(val maxVisits: Int = 15) {
        /** The game has new data, or it is a new day, so it goes to its title. This can come up over any screen. */
        ToTitle,

        /** Whether to go on with the battle in which the game was closed. The title is behind it. */
        ContinueBattle,
        Title,

        /** An explanation, with an X at the top right. The marks of the other screens can be seen next to it. */
        Help,
        Battle(Int.MAX_VALUE),
        Defeated,
        OutOfAp,
        InventoryFull,
        Repeat,
        FriendRequest,
        Results,
        Drops,
        RankUp,
        SupportList(3),
        InterludeEnd,

        /** For a login bonus, with a button at the bottom */
        Notice,

        /** The news have an X at the top right */
        News,

        /** Whether the game may choose the party, as only some servants can go there. It takes a support for those that are missing. */
        AutoParty(3),

        /** The party that it has chosen, to be confirmed */
        AutoPartyDone(3),

        /** Who has to be in the party for this quest. The buttons of [AutoParty] look much like the one here. */
        PartyRules,

        /** Whether to start a quest that has no battle, or one that shows a scene first and lets the party be chosen after it */
        StartQuestion,

        /** The game asks for a tap anywhere */
        Touch,

        /** The Terminal, a map or a quest list. The way to a quest leads over several of them. */
        Menu(40),
        Party(5),

        /** There can be several scenes one after the other */
        Story,

        /** For the bond with a servant */
        CraftEssence,
        CraftEssenceDetails,
    }

    private class Totals(var wins: Int = 0, var turns: Int = 0, var fallbackTurns: Int = 0)

    private val totals = Totals()
    private var player: TurnPlayer? = null

    /** Who has played this battle until the party was revived */
    private var before: TurnPlayer? = null
    private val isInBattle get() = player != null || before != null
    protected var storyBattle: StoryBattle? = null
        private set

    /** How often a battle was started since the last one that has begun */
    private var starts = 0

    /** From the party screen of this quest, `null` if that wasn't seen */
    private var setup: BattleSetup? = null

    /** Whether one was chosen for the battle that comes. A quest that is repeated has no party screen after that. */
    private var isNewSupport = false

    protected val wins get() = totals.wins

    /** That were begun */
    protected var battles = 0
        private set

    /** What is known before the party screen is seen */
    protected open fun firstSetup() = parts.files.setup() ?: BattleSetup(party = emptyList())

    protected open val comebacks get() = Comebacks()

    protected open val apples get() = 0

    protected open val rewards: MissionRewards? get() = null

    /** How far the story is, to show it */
    protected open val place: StoryBattle.Place? get() = null

    /**
     * The party was defeated, and the screen of that is still there.
     *
     * @param last what was known of the battle before the end
     * @return whether it was revived, so that the battle goes on
     */
    protected open fun revives(last: AiBattleState?) = false

    /** The party was defeated, and the screen of that is still there. @return why the run is over, or `null` to go on */
    protected open fun onDefeat(): ExitReason? = ExitReason.Defeated

    /** The game doesn't start the quest with the party that is chosen. @return why the run is over, or `null` to go on */
    protected open fun onRefused(): ExitReason? = throw ScreenLostException("The quest does not start with this party")

    /** The battle that [storyBattle] tells, if that is known, was won */
    protected open fun onWin(turns: Int) = Unit

    /** Deals with one of [screens]. @return why the run is over, or `null` to go on */
    protected abstract fun on(screen: Screen): ExitReason?

    override fun script(): Nothing {
        var isReady = false
        parts.button.status = RunStatus(RunActivity.Starting)
        val reason = try {
            parts.models.use { models ->
                models.prepare()
                parts.files.checkAccount()
                // Only to complain about it before anything is tapped
                parts.files.setup()?.let { BattlePlan(it, parts.files.tables) }
                parts.files.faces
                val story = parts.files.storyBattles
                isReady = true

                parts.game.use { play(story) }
            }
        } catch (_: ScriptAbortException) {
            ExitReason.Abort
        } catch (_: RehearsalException) {
            ExitReason.NotRehearsable
        } catch (e: ScreenLostException) {
            ExitReason.ScreenLost(e)
        } catch (e: PartyTooSmallException) {
            ExitReason.PartyTooSmall(e.number)
        } catch (e: ScanException) {
            ExitReason.Unreadable(e)
        } catch (e: BattleSetupException) {
            ExitReason.NotReady(e)
        } catch (e: Exception) {
            // Until then, only the files can be the reason
            if (isReady) ExitReason.Unexpected(e) else ExitReason.NotReady(e)
        } finally {
            parts.button.status = null
        }
        endBattle(isWon = reason == ExitReason.Won)

        throw ExitException(
            reason,
            totals.wins,
            totals.turns,
            totals.fallbackTurns,
            storyBattle,
            comebacks,
            apples,
            rewards,
        )
    }

    override fun pausedStatus() = null

    /** See [Screen.maxVisits]. */
    protected open fun maxVisits(screen: Screen) = screen.maxVisits

    private fun play(story: List<StoryBattle>): ExitReason {
        var last: Screen? = null
        var visits = 0
        var steps = 0

        while (true) {
            val screen = waitForScreen(isFirst = last == null)
            if (screen != last) {
                last = screen
                visits = 0
                steps++
            }
            visits++
            if (screen in TITLE) {
                if (visits == 1 &&
                    screen == Screen.ToTitle
                ) {
                    log("The game goes to its title. The run goes on after that")
                }
                // Nothing of it is left on the way back
                endBattle(isWon = false)
                starts = 0
            }
            if (screen == Screen.Battle) steps = 0
            // In case its end was not on the screen for long enough
            if (screen in BEFORE_BATTLE) endBattle(isWon = false)
            if (visits > maxVisits(screen) || steps > MAX_STEPS) throw ScreenLostException("Can't get past: $screen")
            show(activity(screen))

            val reason = beforeTitle { deal(screen, story) }
            if (reason != null) return reason

            500.milliseconds.wait()
        }
    }

    /**
     * Whatever could not be done because the game goes to its title does not end the run. It begins at the Terminal again.
     *
     * @return `null` to go on
     */
    private fun beforeTitle(deal: () -> ExitReason?): ExitReason? {
        val reason = try {
            deal() ?: return null
        } catch (e: ScreenLostException) {
            if (isAtTitle()) return null
            throw e
        }

        return reason.takeUnless { isAtTitle() }
    }

    /** It can still be on its way there. */
    private fun isAtTitle(): Boolean {
        repeat(TITLE_LOOKS) { i ->
            if (i > 0) 1.seconds.wait()
            if (useSameSnapIn { TITLE.any { it in screens && isShown(it) } }) return true
        }

        return false
    }

    private fun deal(screen: Screen, story: List<StoryBattle>): ExitReason? = when (screen) {
        Screen.Battle -> if (isRehearsal) rehearse(story) else playTurn(story)

        Screen.Defeated -> if (revives(player?.lastState)) {
            onRevived()
            null
        } else {
            endBattle(isWon = false)
            onDefeat()
        }

        Screen.SupportList -> if (parts.questStart.pickSupport()) {
            isNewSupport = true
            null
        } else {
            ExitReason.NoSupport
        }

        Screen.Party -> if (++starts > MAX_STARTS) {
            starts = 0
            onRefused()
        } else {
            setup = parts.questStart.start(firstSetup())
            // The battle can be there before it is looked for
            show(RunActivity.Battle)
            null
        }

        Screen.AutoParty -> {
            parts.questStart.leaveToGame()
            places.autoPartyYesRegion.find(pictures[Marks.AutoPartyYes])?.region?.click()
                ?: click(places.autoPartyClick)
            null
        }

        Screen.AutoPartyDone -> {
            press(pictures[Marks.ConfirmParty], places.startQuestRegion)
            null
        }

        Screen.Story -> {
            skipStory()
            null
        }

        Screen.ToTitle -> {
            click(places.toTitleClick)
            null
        }

        Screen.ContinueBattle -> {
            log("The game was closed in a battle, which goes on now")
            click(places.continueBattleClick)
            5.seconds.wait()
            null
        }

        Screen.Title -> {
            click(locations.middleOfScreenClick)
            // It loads for a while
            5.seconds.wait()
            null
        }

        else -> on(screen)
    }

    /** What to say about the run while it deals with [screen] */
    protected open fun activity(screen: Screen) = when (screen) {
        Screen.Battle, Screen.Defeated -> RunActivity.Battle

        Screen.SupportList -> RunActivity.Support

        Screen.Party, Screen.PartyRules, Screen.AutoParty, Screen.AutoPartyDone -> RunActivity.Party

        Screen.Story, Screen.Touch -> RunActivity.Talk

        Screen.Results, Screen.Drops, Screen.RankUp, Screen.CraftEssence, Screen.CraftEssenceDetails,
        Screen.FriendRequest, Screen.InterludeEnd, Screen.Repeat,
        -> RunActivity.Results

        else -> RunActivity.NextQuest
    }

    /** Our line over the game folds up before anything that it covers is read. */
    private fun show(activity: RunActivity) {
        val before = parts.button.status
        parts.button.status = RunStatus(activity, wins, place)
        if (activity.shape != before?.activity?.shape && activity.shape != RunLine.Shape.Open) FOLDS.wait()
    }

    private fun playTurn(story: List<StoryBattle>): ExitReason? {
        val player = player ?: newPlayer(story)
        if (player.played >= player.maxTurns) return ExitReason.TooManyTurns

        prefs.waitBeforeTurn.wait()
        player.playTurn()
        storyBattle = player.storyBattle

        return null
    }

    /** Whether it only says what it would do in the next turn. `RehearsalFence` holds back everything else. */
    protected open val isRehearsal get() = false

    private fun rehearse(story: List<StoryBattle>): ExitReason {
        var rehearsal: Rehearsal? = null
        val player = newPlayer(story, "Rehearsal: ") { plan -> Rehearsal(parts.game, plan).also { rehearsal = it } }
        try {
            player.playTurn()
        } catch (_: RehearsalOverException) {
            // The steps until then are known
        }
        storyBattle = player.storyBattle

        return ExitReason.Rehearsed(rehearsal?.steps.orEmpty())
    }

    /** Whether the player has said that the battle has a gimmick, so that it is worth the time to look at everything */
    protected open val isGimmick get() = false

    /** Whether this run goes through the story */
    protected open val isStory get() = false

    /** @param mark before all that it logs */
    private fun newPlayer(
        story: List<StoryBattle>,
        mark: String = "",
        game: (BattlePlan) -> BattleGame = { parts.game },
    ): TurnPlayer {
        val setup = setup ?: parts.party.inBattle(
            isNewSupport,
            picked = if (isNewSupport) parts.questStart.support?.servant else null,
        )
        val plan = BattlePlan(setup, parts.files.tables)
        // After it was revived, the party is still in the same battle
        if (before == null) parts.models.begin()
        val player =
            TurnPlayer(plan, parts.models, game(plan), parts.battles.finder(story, isStory), isGimmick) {
                log(mark + it)
            }
        parts.game.start(setup.party)
        before?.let(player::goesOnFrom)
        before = null
        this.player = player
        battles++
        starts = 0

        return player
    }

    /** The same battle goes on, but nobody knows who of the party is in front now. So it is looked at like one that was found. */
    private fun onRevived() {
        val player = player ?: return
        count(player)
        before = player
        this.player = null
        // The party screen came after the support was chosen
        if (setup != null) isNewSupport = false
        setup = null
    }

    private fun count(player: TurnPlayer) {
        totals.turns += player.played
        totals.fallbackTurns += player.fallbackTurns
    }

    /** Whatever comes next is another battle. */
    protected fun endBattle(isWon: Boolean) {
        before = null
        val player = player ?: return
        count(player)
        this.player = null
        setup = null
        isNewSupport = false
        if (isWon) {
            totals.wins++
            onWin(player.turn)
            log("Won in ${player.turn} turns")
        }
    }

    /** Goes on from a screen that only has to be closed. */
    protected fun pass(screen: Screen) {
        when (screen) {
            Screen.Results -> {
                endBattle(isWon = true)
                // The first taps only finish the animations
                locations.resultClick.click(times = 3)
            }

            Screen.Drops -> locations.resultMatRewardsRegion.click()

            Screen.RankUp, Screen.CraftEssence, Screen.Touch -> locations.middleOfScreenClick.click()

            Screen.CraftEssenceDetails -> locations.resultCeRewardCloseClick.click()

            Screen.FriendRequest -> locations.resultFriendRequestRejectClick.click()

            Screen.InterludeEnd -> locations.interludeCloseClick.click()

            // This costs AP and nothing else
            Screen.StartQuestion -> press(pictures[Marks.StartYes], places.startYesRegion)

            Screen.Notice -> press(pictures[Marks.NoticeClose], places.noticeCloseRegion)

            Screen.PartyRules -> press(pictures[Marks.NoticeClose], places.rulesCloseRegion)

            Screen.News -> press(pictures[Marks.NewsClose], places.newsCloseRegion)

            Screen.Help -> press(pictures[Marks.HelpClose], places.helpCloseRegion)

            else -> error("$screen is the same in all runs")
        }
    }

    private fun click(place: Location) {
        place.click()
        2.seconds.wait()
    }

    private fun press(button: Pattern, region: Region) {
        tap(button, region)
        2.seconds.wait()
    }

    /** @return `false` if the question is gone already */
    protected fun closeRepeat(): Boolean {
        val repeat = locations.continueRegion.find(images[Images.Repeat]) ?: return false
        places.continueCloseClick(repeat.region).click()
        2.seconds.wait()

        return true
    }

    private fun skipStory() {
        locations.menuStorySkipClick.click()
        500.milliseconds.wait()

        // In case it was no story: in a battle, the next tap would land on a skill
        if (useSameSnapIn { currentScreen() } in listOf(null, Screen.Story)) {
            locations.menuStorySkipYesClick.click()
            1.seconds.wait()
        }
    }

    /** How long the game may show something that isn't known */
    protected open val patience = 2.minutes

    /** @param isFirst whether the run has just been started, maybe from another menu */
    private fun waitForScreen(isFirst: Boolean): Screen {
        var start = TimeSource.Monotonic.markNow()
        var looked = start
        var loadsSince: TimeSource.Monotonic.ValueTimeMark? = null
        var wait = if (isFirst) FIRST_UNKNOWN_FOR else UNKNOWN_FOR
        var lastSeen: Screen? = null
        while (start.elapsedNow() < patience) {
            var isLoading = false
            var isOffline = false
            val screen = useSameSnapIn {
                isOffline = parts.connectionRetry.needsToRetry()
                currentScreen() ?: null.also { isLoading = parts.loading.isShown() }
            }
            // For a moment, a Noble Phantasm can look like the button that skips a story
            val isSure = screen != Screen.Story || !isInBattle || lastSeen == screen
            lastSeen = screen
            when {
                // The screen behind the question may still be in view. On that of a defeat other buttons cost something
                isOffline && screen != Screen.Defeated -> parts.connectionRetry.retry()

                screen != null && isSure -> return screen

                // What comes next gets its full time, but this must not last forever either
                isLoading -> {
                    val now = TimeSource.Monotonic.markNow()
                    val since = loadsSince ?: now.also { loadsSince = it }
                    if (since.elapsedNow() >= patience) {
                        throw ScreenLostException("The game was still loading after $patience")
                    }
                    start = now
                    looked = now
                }

                // Animations and movies take longer than that too, but have no X
                Screen.Help in screens && looked.elapsedNow() >= wait -> {
                    if (isInBattle || !parts.windows.leaveMenu()) parts.windows.close()
                    looked = TimeSource.Monotonic.markNow()
                    wait = UNKNOWN_FOR
                }
            }
            if (!isLoading) loadsSince = null
            300.milliseconds.wait()
        }

        throw ScreenLostException("No known screen for $patience")
    }

    private fun currentScreen() = Screen.entries.firstOrNull { it in screens && isShown(it) }

    private fun isShown(screen: Screen) = when (screen) {
        Screen.ToTitle -> knows(Marks.ToTitle) && pictures[Marks.ToTitle] in places.toTitleRegion

        Screen.ContinueBattle -> knows(Marks.ContinueBattle) &&
            pictures[Marks.ContinueBattle] in places.continueBattleRegion

        Screen.Title -> knows(Marks.TitleLink) && pictures[Marks.TitleLink] in places.titleLinkRegion

        Screen.Battle -> parts.caster.isIdle()

        Screen.Defeated -> images[Images.Withdraw] in locations.withdrawRegion

        Screen.OutOfAp -> images[Images.Stamina] in locations.staminaScreenRegion

        Screen.InventoryFull -> images[Images.InventoryFull] in locations.inventoryFullRegion

        Screen.Repeat -> images[Images.Repeat] in locations.continueRegion

        Screen.FriendRequest -> images[Images.SupportExtra] in locations.resultFriendRequestRegion

        Screen.Results -> images[Images.Result] in locations.resultScreenRegion ||
            images[Images.MasterExp] in locations.resultMasterExpRegion ||
            images[Images.Bond] in locations.resultBondRegion ||
            images[Images.MasterLevelUp] in locations.resultMasterLvlUpRegion ||
            images[Images.QuestReward] in locations.resultQuestRewardRegion

        Screen.Drops -> images[Images.MatRewards] in locations.resultMatRewardsRegion

        Screen.RankUp -> images[Images.RankUp] in locations.rankUpRegion

        Screen.SupportList -> parts.questStart.isSupportList()

        Screen.InterludeEnd -> images[Images.Close] in locations.interludeEndScreenClose

        Screen.Notice -> knows(Marks.NoticeClose) && pictures[Marks.NoticeClose] in places.noticeCloseRegion

        Screen.News -> knows(Marks.NewsClose) &&
            places.newsCloseRegion.exists(pictures[Marks.NewsClose], similarity = MIN_X)

        Screen.Help -> knows(Marks.HelpClose) &&
            places.helpCloseRegion.exists(pictures[Marks.HelpClose], similarity = MIN_X)

        // The party stands behind it
        Screen.PartyRules -> knows(Marks.NoticeClose) && pictures[Marks.NoticeClose] in places.rulesCloseRegion &&
            parts.questStart.isParty()

        Screen.AutoParty -> isAskedForAutoParty()

        Screen.AutoPartyDone -> knows(Marks.ConfirmParty) && pictures[Marks.ConfirmParty] in places.startQuestRegion

        Screen.StartQuestion -> knows(Marks.StartQuestion) && isAskedToStart()

        Screen.Touch ->
            knows(Marks.TouchScreen) &&
                places.touchScreenRegion.exists(pictures[Marks.TouchScreen], similarity = MIN_TOUCH)

        Screen.Menu -> images[Images.Menu] in locations.menuScreenRegion

        Screen.Party -> parts.questStart.isParty()

        Screen.Story -> locations.menuStorySkipRegion.exists(
            images[Images.StorySkip],
            // It is small, so the animations of a battle can look like it. The real one has 0.95.
            similarity = if (isInBattle) 0.85 else 0.7,
        )

        Screen.CraftEssence -> locations.resultCeRewardRegion.exists(images[Images.Bond10Reward], similarity = 0.75)

        Screen.CraftEssenceDetails -> images[Images.CEDetails] in locations.resultCeRewardDetailsRegion
    }

    /** Some of these have only been seen in Korean */
    private fun knows(mark: Marks) = prefs.gameServer is GameServer.Kr || pictures.has(mark)

    /** Taps [image], which [isShown] has just found there. */
    protected fun tap(image: Pattern, region: Region) = region.find(image)?.region?.click()

    protected fun log(text: String) = talk.say(text)

    private companion object {
        val TITLE = setOf(Screen.ToTitle, Screen.ContinueBattle, Screen.Title)
        const val TITLE_LOOKS = 4
        val BEFORE_BATTLE = setOf(Screen.Menu, Screen.SupportList, Screen.Party)

        /** Other screens reach 0.66 */
        const val MIN_X = 0.85

        /** Other screens reach 0.50 */
        const val MIN_TOUCH = 0.7

        /** Of a battle that doesn't begin: the game says what is wrong with the party, and shows it again */
        const val MAX_STARTS = 4

        /** Changes of the screen without a battle */
        const val MAX_STEPS = 120

        /** After so long without a known screen, a window may lie over it */
        val UNKNOWN_FOR = 10.seconds
        val FIRST_UNKNOWN_FOR = 2.seconds

        /** So long it takes until a screenshot shows the line in its new shape */
        val FOLDS = 300.milliseconds
    }
}
