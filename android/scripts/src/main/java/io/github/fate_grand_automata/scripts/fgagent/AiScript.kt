package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.ai.PolicyInference
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.ScanException
import io.github.fate_grand_automata.scripts.modules.ConnectionRetry
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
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
    val game: LiveBattleGame,
    val caster: SkillCaster,
    val questStart: QuestStart,
    val party: PartyFinder,
    val connectionRetry: ConnectionRetry,
)

/**
 * A run in which the model plays. What this has in common for all of them: it picks supports, starts quests, plays battles and
 * skips talks. What to do on the other screens is up to the subclass.
 *
 * It never revives the party: that costs Command Spells or Saint Quartz.
 *
 * @param screens those that are looked for. All others are waited for to go away.
 */
abstract class AiScript(
    exitManager: ExitManager,
    api: IFgoAutomataApi,
    private val parts: AiParts,
    private val screens: Set<Screen>,
) : EntryPoint(exitManager),
    IFgoAutomataApi by api {
    sealed class ExitReason(val cause: Exception? = null) {
        data object Won : ExitReason()
        data object Defeated : ExitReason()
        data object TooManyTurns : ExitReason()
        data object NoSupport : ExitReason()
        data object OutOfAp : ExitReason()
        data object InventoryFull : ExitReason()

        /** No quest of the story is marked as the next one */
        data object NoStoryQuest : ExitReason()

        // After a defeat in the story: nothing that can be done now helps enough, the player has not allowed what would help,
        // embers were used but the level stays the same, or there is no daily quest to farm
        data object TooHard : ExitReason()
        data object RaisingNotAllowed : ExitReason()
        data object RaisingFailed : ExitReason()
        data object NoDailyQuest : ExitReason()
        data object Abort : ExitReason()

        /** The party or the model can't be used */
        class NotReady(cause: Exception) : ExitReason(cause)
        class ScreenLost(cause: Exception) : ExitReason(cause)

        /** Something of the account could not be read after a servant was raised or a daily quest was won. */
        class Unreadable(cause: Exception) : ExitReason(cause)
        class Unexpected(cause: Exception) : ExitReason(cause)
    }

    /**
     * What was done after battles of the story that were lost.
     *
     * @param raises how often a servant got a higher level, a better skill or an ascension
     * @param summons how many times ten with Friend Points
     * @param quartzSummons how many times eleven with Saint Quartz
     */
    data class Comebacks(
        val defeats: Int = 0,
        val raises: Int = 0,
        val dailyQuests: Int = 0,
        val summons: Int = 0,
        val quartzSummons: Int = 0,
    )

    /**
     * @param wins battles that were won
     * @param turns of all battles
     * @param fallbackTurns turns in which the cards were not picked by the model
     * @param storyBattle the last one. `null` if it was another battle, or if it could not be told
     */
    class ExitException(
        val reason: ExitReason,
        val wins: Int,
        val turns: Int,
        val fallbackTurns: Int,
        val storyBattle: StoryBattle?,
        val comebacks: Comebacks,
    ) : Exception(reason.cause)

    /**
     * In the order in which they are looked for: dialogs come before the screens that stay visible behind them.
     *
     * @param maxVisits how often to deal with it in a row before giving up
     */
    enum class Screen(val maxVisits: Int = 15) {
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

        /** The news and explanations have an X at the top right */
        News,
        Help,

        /** Whether to start a quest that shows a scene first, and lets the party be chosen right before the battle */
        StartQuestion,

        /** The game asks for a tap anywhere */
        Touch,

        /** The Terminal, a map or a quest list. The way to a quest leads over several of them. */
        Menu(25),
        Party(3),

        /** There can be several scenes one after the other */
        Story,

        /** For the bond with a servant */
        CraftEssence,
        CraftEssenceDetails,
    }

    private class Totals(var wins: Int = 0, var turns: Int = 0, var fallbackTurns: Int = 0)

    private val totals = Totals()
    private var player: TurnPlayer? = null
    protected var storyBattle: StoryBattle? = null
        private set

    /** From the party screen of this quest, `null` if that wasn't seen */
    private var setup: BattleSetup? = null

    protected val wins get() = totals.wins

    /** What is known before the party screen is seen */
    protected open fun firstSetup() = parts.files.setup() ?: BattleSetup(party = emptyList())

    protected open val comebacks get() = Comebacks()

    /** The party was defeated, and the screen of that is still there. @return why the run is over, or `null` to go on */
    protected open fun onDefeat(): ExitReason? = ExitReason.Defeated

    /** Deals with one of [screens]. @return why the run is over, or `null` to go on */
    protected abstract fun on(screen: Screen): ExitReason?

    override fun script(): Nothing {
        var isReady = false
        val reason = try {
            parts.files.openPolicy().use { policy ->
                // Only to complain about it before anything is tapped
                parts.files.setup()?.let { BattlePlan(it, parts.files.tables) }
                parts.files.faces
                val story = parts.files.storyBattles
                isReady = true

                parts.game.use { play(story, policy) }
            }
        } catch (_: ScriptAbortException) {
            ExitReason.Abort
        } catch (e: ScreenLostException) {
            ExitReason.ScreenLost(e)
        } catch (e: ScanException) {
            ExitReason.Unreadable(e)
        } catch (e: BattleSetupException) {
            ExitReason.NotReady(e)
        } catch (e: Exception) {
            // Until then, only the files can be the reason
            if (isReady) ExitReason.Unexpected(e) else ExitReason.NotReady(e)
        }
        endBattle(isWon = reason == ExitReason.Won)

        throw ExitException(reason, totals.wins, totals.turns, totals.fallbackTurns, storyBattle, comebacks)
    }

    override fun pausedStatus() = null

    private fun play(story: List<StoryBattle>, policy: PolicyInference): ExitReason {
        var last: Screen? = null
        var visits = 0
        var steps = 0

        while (true) {
            val screen = waitForScreen()
            if (screen != last) {
                last = screen
                visits = 0
                steps++
            }
            visits++
            if (screen == Screen.Battle) steps = 0
            // In case its end was not on the screen for long enough
            if (screen in BEFORE_BATTLE) endBattle(isWon = false)
            if (visits > screen.maxVisits || steps > MAX_STEPS) throw ScreenLostException("Can't get past: $screen")

            val reason = when (screen) {
                Screen.Battle -> playTurn(story, policy)

                Screen.Defeated -> {
                    endBattle(isWon = false)
                    onDefeat()
                }

                Screen.SupportList -> if (parts.questStart.pickSupport()) null else ExitReason.NoSupport

                Screen.Party -> {
                    setup = parts.questStart.start(firstSetup())
                    null
                }

                Screen.Story -> {
                    skipStory()
                    null
                }

                else -> on(screen)
            }
            if (reason != null) return reason

            500.milliseconds.wait()
        }
    }

    private fun playTurn(story: List<StoryBattle>, policy: PolicyInference): ExitReason? {
        val player = player ?: newPlayer(story, policy)
        if (player.turn >= player.maxTurns) return ExitReason.TooManyTurns

        prefs.waitBeforeTurn.wait()
        player.playTurn()
        storyBattle = player.storyBattle

        return null
    }

    private fun newPlayer(story: List<StoryBattle>, policy: PolicyInference): TurnPlayer {
        val setup = setup ?: parts.party.inBattle()
        val plan = BattlePlan(setup, parts.files.tables)
        val player = TurnPlayer(plan, parts.files.tables, policy, parts.game, story, ::log)
        parts.game.start(setup.party)
        this.player = player

        return player
    }

    /** Whatever comes next is another battle. */
    protected fun endBattle(isWon: Boolean) {
        val player = player ?: return
        totals.turns += player.turn
        totals.fallbackTurns += player.fallbackTurns
        this.player = null
        setup = null
        if (isWon) {
            totals.wins++
            log("Won in ${player.turn} turns")
        }
    }

    private fun skipStory() {
        locations.menuStorySkipClick.click()
        500.milliseconds.wait()

        // In case it was no story: in a battle, the next tap would land on a skill
        if (useSameSnapIn { currentScreen() } in listOf(null, Screen.Story)) {
            locations.menuStorySkipYesClick.click()
            2.seconds.wait()
        }
    }

    /** How long the game may show something that isn't known */
    protected open val patience = 2.minutes

    private fun waitForScreen(): Screen {
        val start = TimeSource.Monotonic.markNow()
        while (start.elapsedNow() < patience) {
            val screen = useSameSnapIn { currentScreen() }
            when {
                screen != null -> return screen
                parts.connectionRetry.needsToRetry() -> parts.connectionRetry.retry()
            }
            300.milliseconds.wait()
        }

        throw ScreenLostException("No known screen for $patience")
    }

    private fun currentScreen() = Screen.entries.firstOrNull { it in screens && isShown(it) }

    private fun isShown(screen: Screen) = when (screen) {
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

        // There are only samples of the Korean ones
        Screen.Notice -> isKorean && images[Images.NoticeClose] in locations.noticeCloseRegion

        Screen.News -> isKorean && locations.newsCloseRegion.exists(images[Images.NewsClose], similarity = MIN_X)

        Screen.Help -> isKorean && locations.helpCloseRegion.exists(images[Images.HelpClose], similarity = MIN_X)

        Screen.StartQuestion -> isKorean && images[Images.StartQuestion] in locations.startQuestionRegion

        Screen.Touch ->
            isKorean &&
                locations.touchScreenRegion.exists(images[Images.TouchScreen], similarity = MIN_TOUCH)

        Screen.Menu -> images[Images.Menu] in locations.menuScreenRegion

        Screen.Party -> parts.questStart.isParty()

        Screen.Story -> locations.menuStorySkipRegion.exists(images[Images.StorySkip], similarity = 0.7)

        Screen.CraftEssence -> locations.resultCeRewardRegion.exists(images[Images.Bond10Reward], similarity = 0.75)

        Screen.CraftEssenceDetails -> images[Images.CEDetails] in locations.resultCeRewardDetailsRegion
    }

    private val isKorean get() = prefs.gameServer is GameServer.Kr

    /** Taps [image], which [isShown] has just found there. */
    protected fun tap(image: Images, region: Region) = region.find(images[image])?.region?.click()

    protected fun log(text: String) = messages.log(ScriptLog.FgAgent(text))

    private companion object {
        val BEFORE_BATTLE = setOf(Screen.Menu, Screen.SupportList, Screen.Party)

        /** Other screens reach 0.66 */
        const val MIN_X = 0.85

        /** Other screens reach 0.50 */
        const val MIN_TOUCH = 0.7

        /** Changes of the screen without a battle */
        const val MAX_STEPS = 120
    }
}
