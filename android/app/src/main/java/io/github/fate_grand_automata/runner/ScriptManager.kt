package io.github.fate_grand_automata.runner

import android.app.Service
import android.content.ClipboardManager
import android.content.Context
import android.content.DialogInterface
import android.widget.Toast
import androidx.compose.runtime.Composable
import dagger.hilt.EntryPoints
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.android.scopes.ServiceScoped
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.accessibility.TapperService
import io.github.fate_grand_automata.data.GameDataUpdates
import io.github.fate_grand_automata.di.laplace.LaplaceEntryPoint
import io.github.fate_grand_automata.di.script.ScriptComponent
import io.github.fate_grand_automata.di.script.ScriptComponentBuilder
import io.github.fate_grand_automata.di.script.ScriptEntryPoint
import io.github.fate_grand_automata.di.service.ServiceCoroutineScope
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.entrypoints.AutoCraftEssence
import io.github.fate_grand_automata.scripts.entrypoints.AutoFriendGacha
import io.github.fate_grand_automata.scripts.entrypoints.AutoGiftBox
import io.github.fate_grand_automata.scripts.entrypoints.AutoLottery
import io.github.fate_grand_automata.scripts.entrypoints.AutoServantLevel
import io.github.fate_grand_automata.scripts.entrypoints.AutoSkillUpgrade
import io.github.fate_grand_automata.scripts.entrypoints.SupportImageMaker
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.AiScript
import io.github.fate_grand_automata.scripts.fgagent.LostScreen
import io.github.fate_grand_automata.scripts.fgagent.RehearsedStep
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount
import io.github.fate_grand_automata.scripts.fgagent.account.EssenceWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MissionGoal
import io.github.fate_grand_automata.scripts.fgagent.account.ServantChange
import io.github.fate_grand_automata.scripts.fgagent.account.WeeklyMission
import io.github.fate_grand_automata.scripts.fgagent.party.AiParty
import io.github.fate_grand_automata.scripts.fgagent.party.PartyProblem
import io.github.fate_grand_automata.scripts.models.SkillUpgradeState
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.safety.ForbiddenTapException
import io.github.fate_grand_automata.shizuku.ShizukuConnection
import io.github.fate_grand_automata.ui.exit.BattleExit
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.ui.laplace.WithMotion
import io.github.fate_grand_automata.ui.launcher.LaplaceLauncher
import io.github.fate_grand_automata.ui.launcher.ScriptLauncherResponse
import io.github.fate_grand_automata.ui.launcher.title
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIState
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIStateHolder
import io.github.fate_grand_automata.ui.support_img_namer.showSupportImageNamer
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.FakedComposeView
import io.github.fate_grand_automata.util.ImageLoader
import io.github.fate_grand_automata.util.KnownException
import io.github.fate_grand_automata.util.RunLog
import io.github.fate_grand_automata.util.ScriptMessages
import io.github.fate_grand_automata.util.ScriptState
import io.github.fate_grand_automata.util.StorageProvider
import io.github.fate_grand_automata.util.displayMessage
import io.github.fate_grand_automata.util.messageAndStackTrace
import io.github.fate_grand_automata.util.set
import io.github.fate_grand_automata.util.showOverlayDialog
import io.github.fate_grand_automata.util.showOverlaySheet
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ScreenshotService
import io.github.lib_automata.ScriptAbortException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import timber.log.Timber
import java.util.concurrent.atomic.AtomicBoolean
import javax.inject.Inject
import kotlin.coroutines.resume
import kotlin.time.Duration.Companion.milliseconds

@ServiceScoped
class ScriptManager @Inject constructor(
    private val service: Service,
    @param:ApplicationContext private val context: Context,
    private val imageLoader: ImageLoader,
    private val preferences: IPreferences,
    private val prefsCore: PrefsCore,
    private val storageProvider: StorageProvider,
    private val messages: ScriptMessages,
    private val uiStateHolder: ScriptRunnerUIStateHolder,
    private val clipboardManager: ClipboardManager,
    private val messageBox: ScriptRunnerMessageBox,
    @param:ServiceCoroutineScope private val scope: CoroutineScope,
    private val launcherResponseHandler: ScriptLauncherResponseHandler,
    private val shizukuConnection: ShizukuConnection,
    private val talk: RunTalk,
    private val aiFiles: AiFiles,
    private val accountFiles: AndroidAccountFiles,
    private val mock: MockBattle,
    private val updates: GameDataUpdates,
) {
    var scriptState: ScriptState = ScriptState.Stopped
        private set

    /**
     * Native resources of the current [ScriptComponent], such as the Tesseract context and the
     * cached screenshot. Held so they can be freed as soon as the run ends instead of waiting on
     * the finalizer.
     */
    @Volatile
    private var runResources: List<AutoCloseable> = emptyList()

    /**
     * Set while [startScript] prepares a run. [scriptState] stays [ScriptState.Stopped] until the
     * script thread starts, and the play button is enabled again before that.
     */
    private val isStarting = AtomicBoolean(false)

    @Synchronized
    fun releaseRunResources() {
        val resources = runResources
        runResources = emptyList()

        for (resource in resources) {
            runCatching { resource.close() }
                .onFailure { e -> Timber.w(e, "Failed to release $resource") }
        }
    }

    /**
     * Frees the run's resources now, unless a run is being prepared or a script is running: those
     * are still using them and free them themselves when they end.
     */
    fun releaseRunResourcesUnlessRunning() {
        if (scriptState is ScriptState.Stopped && !isStarting.get()) {
            releaseRunResources()
        }
    }

    private suspend fun showBattleExit(context: Context, exception: AutoBattle.ExitException) =
        showExitDialog(context) { onClose ->
            BattleExit(
                exception = exception,
                prefs = preferences,
                prefsCore = prefsCore,
                onClose = onClose,
                onCopy = {
                    clipboardManager.set(context, exception)
                },
            )
        }

    /**
     * Shows [content] in an overlay dialog and suspends until the dialog is dismissed.
     * @param content receives a callback that dismisses the dialog
     */
    private suspend fun showExitDialog(context: Context, content: @Composable (onClose: () -> Unit) -> Unit) =
        withContext(Dispatchers.Main) {
            suspendCancellableCoroutine { continuation ->
                var dialog: DialogInterface? = null

                val composeView = FakedComposeView(context) {
                    content { dialog?.dismiss() }
                }

                dialog = showOverlayDialog(context) {
                    setView(composeView.view)

                    setOnDismissListener {
                        composeView.close()
                        continuation.resume(Unit)
                    }
                }
            }
        }

    private fun onScriptExit(e: Exception) {
        // Also if the service has ended meanwhile, when nothing is launched any more
        accountFiles.isRunning = false
        accountFiles.isReading = false
        scope.launch { showScriptExit(e) }
    }

    private suspend fun CoroutineScope.showScriptExit(e: Exception) {
        uiStateHolder.uiState = ScriptRunnerUIState.Idle
        uiStateHolder.isPlayButtonEnabled = false
        imageLoader.clearSupportCache()
        mock.isPutting = false

        // Stop recording
        scriptState.let { state ->
            if (state is ScriptState.Started) {
                scriptState = ScriptState.Stopping(state)
            }

            val recording = when (state) {
                ScriptState.Stopped -> null
                is ScriptState.Started -> state.recording
                is ScriptState.Stopping -> state.start.recording
            }

            if (recording != null) {
                // A little bit of delay so the exit message can be recorded
                launch {
                    try {
                        delay(500.milliseconds)
                        withContext(Dispatchers.Main) {
                            recording.close()
                        }
                    } catch (e: Exception) {
                        val msg = context.getString(R.string.cannot_stop_recording)
                        Timber.e(e, msg)
                        withContext(Dispatchers.Main) {
                            Toast.makeText(service, "$msg: ${e.message}", Toast.LENGTH_SHORT).show()
                        }
                    }

                    uiStateHolder.isRecording = false
                }
            }
        }

        val scriptExitedString by lazy { context.getString(R.string.script_exited) }

        when (e) {
            is SupportImageMaker.ExitException -> {
                when (e.reason) {
                    SupportImageMaker.ExitReason.NotFound -> {
                        val msg = context.getString(R.string.support_img_maker_not_found)

                        messages.notify(msg)
                        messageBox.show(scriptExitedString, msg)
                    }

                    SupportImageMaker.ExitReason.Success -> showSupportImageNamer(context, storageProvider)
                }
            }

            is AutoLottery.ExitException -> {
                val msg = when (e.reason) {
                    AutoLottery.ExitReason.PresentBoxFull -> context.getString(R.string.present_box_full)
                    AutoLottery.ExitReason.RanOutOfCurrency -> context.getString(R.string.lottery_currency_depleted)
                }

                messages.notify(msg)
                messageBox.show(scriptExitedString, msg)
            }

            is AutoGiftBox.ExitException -> {
                val msg = when (val reason = e.reason) {
                    is AutoGiftBox.ExitReason.CannotSelectAnyMore -> context.getString(
                        R.string.picked_exp_stacks,
                        reason.pickedStacks,
                        reason.pickedGoldEmbers,
                    )

                    AutoGiftBox.ExitReason.NoEmbersFound -> context.getString(R.string.no_embers_found)
                }

                messages.notify(msg)
                messageBox.show(scriptExitedString, msg)
            }

            is AutoFriendGacha.ExitException -> {
                val msg = when (val reason = e.reason) {
                    AutoFriendGacha.ExitReason.InventoryFull -> context.getString(R.string.inventory_full)
                    is AutoFriendGacha.ExitReason.Limit -> context.getString(R.string.times_rolled, reason.count)
                    is AutoFriendGacha.ExitReason.NoPoints -> context.getString(R.string.summon_no_points, reason.count)
                    AutoFriendGacha.ExitReason.WrongScreen -> context.getString(R.string.summon_wrong_screen)
                }

                messages.notify(msg)
                messageBox.show(scriptExitedString, msg)
            }

            is AutoBattle.ExitException -> {
                preferences.hidePlayButton = false

                if (e.reason !is AutoBattle.ExitReason.Abort) {
                    messages.notify(scriptExitedString)
                }

                showBattleExit(service, e)
            }

            is AiScript.ExitException -> {
                val msg = aiMessage(e)
                RunLog.add(msg)

                if (e.reason !is AiScript.ExitReason.Abort) {
                    messages.notify(msg)
                    messageBox.show(context.getString(R.string.ai_battle_title), msg, e.cause as? Exception)
                }
            }

            is AiAccount.ExitException -> {
                val msg = accountMessage(e)
                RunLog.add("${AiAccount.MARK} $msg")
                // The message only has the first ones
                e.changes.drop(SHOWN_CHANGES).forEach { RunLog.add(changeText(it)) }
                // The other one only comes for cards that were not there before
                if (e.saved.isNotEmpty() && e.account.unclear.isNotEmpty()) {
                    talk.unclearCards(e.account.unclear.size)
                }

                if (e.reason !is AiAccount.ExitReason.Abort) {
                    messages.notify(msg)
                    messageBox.show(context.getString(R.string.laplace_account), msg, e.cause as? Exception)
                }
            }

            is AiParty.ExitException -> {
                val msg = partyMessage(e)
                RunLog.add("${AiParty.MARK} $msg")
                mock.ended(e.reason is AiParty.ExitReason.Done, msg)

                if (e.reason !is AiParty.ExitReason.Abort) {
                    messages.notify(msg)
                    messageBox.show(context.getString(R.string.laplace_party), msg, e.cause as? Exception)
                }
            }

            is AutoServantLevel.ExitException -> {
                val msg = when (val reason = e.reason) {
                    AutoServantLevel.ExitReason.NoServantSelected ->
                        context.getString(R.string.servant_enhancement_none_selected)

                    is AutoServantLevel.ExitReason.Unexpected -> reason.exception.displayMessage(context)

                    AutoServantLevel.ExitReason.MaxLevelAchieved ->
                        context.getString(R.string.servant_enhancement_max_level)

                    AutoServantLevel.ExitReason.NoEmbersOrQPLeft ->
                        context.getString(R.string.servant_enhancement_no_embers_or_qp_left)

                    AutoServantLevel.ExitReason.Abort ->
                        context.getString(R.string.servant_enhancement_aborted)

                    AutoServantLevel.ExitReason.RedirectAscension ->
                        context.getString(R.string.servant_enhancement_redirect_ascension_success)

                    AutoServantLevel.ExitReason.RedirectGrail ->
                        context.getString(R.string.servant_enhancement_redirect_grail_success)

                    AutoServantLevel.ExitReason.UnableToPerformAscension ->
                        context.getString(R.string.levels_ascension_failed)
                }
                if (e.reason !is AutoServantLevel.ExitReason.Abort) {
                    messages.notify(msg)
                    val isRaised = e.reason !is AutoServantLevel.ExitReason.NoServantSelected &&
                        e.reason !is AutoServantLevel.ExitReason.Unexpected
                    messageBox.show(context.getString(R.string.laplace_levels), msg + readAgain(isRaised))
                }
            }

            is AutoSkillUpgrade.ExitException -> if (e.reason !is AutoSkillUpgrade.ExitReason.Abort) {
                val msg = skillMessage(e)
                messages.notify(msg)
                val isRaised = e.summaries.any { (it.endLevel ?: 0) > (it.startLevel ?: 0) }
                messageBox.show(context.getString(R.string.laplace_skills), msg + readAgain(isRaised), e.reason.cause)
            }

            is ScriptAbortException -> {
                // user aborted. do nothing
            }

            is AutoCraftEssence.ExitException -> {
                val msg = listOfNotNull(
                    context.getString(
                        when (e.end) {
                            EssenceWalk.End.NothingChosen -> R.string.essences_nothing_chosen
                            EssenceWalk.End.HighestLevel -> R.string.essences_highest
                            EssenceWalk.End.NothingLeft -> R.string.essences_nothing_left
                            EssenceWalk.End.TooRare -> R.string.essences_too_rare
                        },
                    ),
                    e.times.takeIf { it > 0 }?.let { context.getString(R.string.essences_times, it) },
                ).joinToString("\n")
                messages.notify(msg)
                messageBox.show(context.getString(R.string.laplace_essences), msg + readAgain(e.times > 0))
            }

            is ScreenLostException -> {
                val msg = context.getString(R.string.ai_battle_screen_lost, e.message)
                messages.notify(msg)
                messageBox.show(scriptExitedString, msg, e)
            }

            is ForbiddenTapException -> {
                val msg = context.getString(R.string.error_forbidden_tap)
                messages.notify(msg)
                messageBox.show(scriptExitedString, msg, e)
            }

            is KnownException -> {
                messages.notify(scriptExitedString)

                messageBox.show(scriptExitedString, e.reason.msg(context))
            }

            else -> {
                println(e.messageAndStackTrace)

                val msg = context.getString(R.string.unexpected_error)
                messages.notify(msg)

                messageBox.show(msg, e.messageAndStackTrace, e)
            }
        }

        scriptState = ScriptState.Stopped
        delay(250.milliseconds)
        uiStateHolder.isPlayButtonEnabled = true
    }

    /** The story chooses its party from what was read of the account, which is older than this. */
    private fun readAgain(isRaised: Boolean) =
        if (isRaised) "\n\n${context.getString(R.string.raised_read_again)}" else ""

    /** Why it ended, and what became of each skill */
    private fun skillMessage(e: AutoSkillUpgrade.ExitException): String {
        val reason = when (val reason = e.reason) {
            AutoSkillUpgrade.ExitReason.Done -> context.getString(
                if (e.summaries.any { it.result == AutoSkillUpgrade.SkillResult.OutOfMaterials }) {
                    R.string.skills_out_of_materials
                } else {
                    R.string.skill_upgrade_done
                },
            )

            AutoSkillUpgrade.ExitReason.RanOutOfQP -> context.getString(R.string.skill_upgrade_ran_out_of_qp)

            AutoSkillUpgrade.ExitReason.NoServantSelected -> context.getString(R.string.laplace_skills_nobody)

            AutoSkillUpgrade.ExitReason.ServantDeselected ->
                context.getString(R.string.skill_upgrade_servant_deselected)

            AutoSkillUpgrade.ExitReason.NoProgress -> context.getString(R.string.skill_upgrade_no_progress)

            AutoSkillUpgrade.ExitReason.Abort -> context.getString(R.string.stopped_by_user)

            is AutoSkillUpgrade.ExitReason.Unexpected -> reason.cause.displayMessage(context)
        }
        val skills = e.summaries.mapIndexedNotNull { i, skill ->
            val levels = skill.startLevel?.let { from ->
                skill.endLevel?.takeIf { it > from }?.let {
                    context.getString(R.string.skill_upgrade_level_change, from, it)
                }
            }
            val missing = when (skill.result) {
                AutoSkillUpgrade.SkillResult.OutOfMaterials -> R.string.skill_upgrade_out_of_materials
                AutoSkillUpgrade.SkillResult.OutOfQP -> R.string.skill_upgrade_out_of_qp
                else -> null
            }?.let { context.getString(it) }

            listOfNotNull(levels, missing).joinToString(", ").ifEmpty { null }
                ?.let { "${context.getString(R.string.skill_upgrade_skill_number, i + 1)}: $it" }
        }

        return (listOf(reason) + skills).joinToString("\n")
    }

    /** Says what to do about it, if that is known. */
    private fun unexpected(cause: Throwable?) = when (cause) {
        is KnownException -> cause.reason.msg(context)
        is ForbiddenTapException -> context.getString(R.string.error_forbidden_tap)
        else -> context.getString(R.string.unexpected_error)
    }

    private fun aiMessage(e: AiScript.ExitException): String {
        val result = when (val reason = e.reason) {
            AiScript.ExitReason.Won -> context.getString(R.string.ai_battle_won, e.turns)

            AiScript.ExitReason.Defeated -> context.getString(R.string.ai_battle_defeated)

            AiScript.ExitReason.TooManyTurns -> context.getString(R.string.ai_battle_too_many_turns)

            AiScript.ExitReason.Abort -> context.getString(R.string.script_exited)

            AiScript.ExitReason.NoSupport -> context.getString(R.string.ai_battle_no_support)

            is AiScript.ExitReason.PartyTooSmall -> reason.number?.let {
                context.getString(R.string.ai_battle_party_too_small, it)
            } ?: context.getString(R.string.ai_battle_shown_party_too_small)

            AiScript.ExitReason.OutOfAp -> context.getString(
                if (e.apples > 0) R.string.free_quests_out_of_apples else R.string.ai_story_out_of_ap,
            )

            AiScript.ExitReason.InventoryFull -> context.getString(R.string.ai_story_inventory_full)

            AiScript.ExitReason.NoStoryQuest -> context.getString(R.string.ai_story_no_quest)

            is AiScript.ExitReason.LastChapterDone ->
                context.getString(R.string.ai_story_last_chapter, reason.chapter)

            AiScript.ExitReason.TooHard -> context.getString(R.string.ai_story_too_hard)

            AiScript.ExitReason.RaisingNotAllowed -> context.getString(R.string.ai_story_raising_not_allowed)

            AiScript.ExitReason.RaisingFailed -> context.getString(R.string.ai_story_raising_failed)

            AiScript.ExitReason.NoDailyQuest -> context.getString(R.string.ai_story_no_daily_quest)

            AiScript.ExitReason.NoFreeQuest -> context.getString(R.string.free_quests_none)

            is AiScript.ExitReason.NoInterlude -> if (reason.leftOut == 0) {
                context.getString(R.string.interludes_none)
            } else {
                context.getString(R.string.interludes_left_out, reason.leftOut)
            }

            AiScript.ExitReason.TooManyDefeats -> context.getString(R.string.free_quests_too_many_defeats)

            is AiScript.ExitReason.Repeated -> context.getString(R.string.farm_done, reason.times)

            AiScript.ExitReason.NotRepeatable -> context.getString(R.string.farm_not_repeatable)

            AiScript.ExitReason.NewCraftEssence -> context.getString(R.string.farm_new_ce)

            AiScript.ExitReason.FirstReward -> context.getString(R.string.farm_first_reward)

            is AiScript.ExitReason.DailyDone -> dailyMessage(reason)

            is AiScript.ExitReason.Rehearsed -> rehearsalMessage(reason)

            AiScript.ExitReason.NotRehearsable -> context.getString(R.string.rehearsal_no_battle)

            is AiScript.ExitReason.NotReady -> context.getString(R.string.ai_battle_not_ready, reason.cause?.message)

            is AiScript.ExitReason.ScreenLost ->
                context.getString(R.string.ai_battle_screen_lost, reason.cause?.message)

            is AiScript.ExitReason.Unreadable -> context.getString(R.string.account_unreadable, reason.cause?.message)

            is AiScript.ExitReason.Unexpected -> unexpected(reason.cause)
        }
        // Only the message for one battle has its turns in it already
        val total = context.getString(R.string.ai_battle_total, e.wins, e.turns)
            .takeIf { e.turns > 0 && e.reason != AiScript.ExitReason.Won && e.reason !is AiScript.ExitReason.Rehearsed }
        val apples = e.apples.takeIf { it > 0 }?.let { context.getString(R.string.free_quests_apples, it) }
        val rewards = e.rewards?.let {
            when {
                it.times == 0 -> context.getString(R.string.rewards_none)
                it.quartz + it.fragments > 0 -> context.getString(R.string.rewards_quartz, it.quartz, it.fragments)
                else -> context.getString(R.string.rewards_other)
            }
        }
        val fallback = e.fallbackTurns.takeIf { it > 0 }?.let { context.getString(R.string.ai_battle_fallback, it) }
        val story = e.storyBattle?.let { context.getString(R.string.ai_battle_story, it.name) }

        val isRaise = preferences.scriptMode == ScriptModeEnum.AiRaise
        val comebacks = with(e.comebacks) {
            listOfNotNull(
                context.getString(R.string.ai_story_comebacks, defeats, raises, dailyQuests)
                    .takeIf { defeats > 0 || (raises > 0 && !isRaise) },
                context.getString(R.string.raise_total, raises, dailyQuests)
                    .takeIf { isRaise && defeats == 0 && raises + dailyQuests > 0 },
                context.getString(R.string.ai_story_summons, summons, quartzSummons)
                    .takeIf { summons + quartzSummons > 0 },
                context.getString(R.string.ai_story_revivals, revivals).takeIf { revivals > 0 },
            ).joinToString("\n").ifEmpty { null }
        }

        return listOfNotNull(story, result, total, apples, comebacks, rewards, fallback).joinToString("\n")
    }

    private fun rehearsalMessage(reason: AiScript.ExitReason.Rehearsed): String {
        fun name(who: RehearsedStep.Who) = accountFiles.catalog.servants[who.number]?.name ?: who.name
        fun on(target: RehearsedStep.Who?) = target?.let { " → ${name(it)}" }.orEmpty()

        fun text(card: RehearsedStep.Card): String {
            val kind = when {
                card.isNp -> R.string.rehearsal_np
                card.type == CardTypeEnum.Buster -> R.string.rehearsal_buster
                card.type == CardTypeEnum.Arts -> R.string.rehearsal_arts
                card.type == CardTypeEnum.Quick -> R.string.rehearsal_quick
                else -> R.string.rehearsal_card
            }.let(context::getString)

            return card.who?.let { "$kind(${name(it)})" } ?: kind
        }

        val steps = reason.steps.mapIndexed { i, step ->
            "${i + 1}. " + when (step) {
                is RehearsedStep.Skill ->
                    context.getString(R.string.rehearsal_skill, name(step.who), step.skill + 1) + on(step.target)

                is RehearsedStep.MasterSkill ->
                    context.getString(R.string.rehearsal_master_skill, step.skill + 1) + on(step.target)

                is RehearsedStep.CommandSpell -> when (step.spell) {
                    AiAction.Spell.NobleGauge -> R.string.rehearsal_spell_np
                    AiAction.Spell.FullHp -> R.string.rehearsal_spell_hp
                }.let(context::getString) + on(step.target)

                is RehearsedStep.OrderChange ->
                    context.getString(R.string.rehearsal_order, name(step.leaves), name(step.enters))

                is RehearsedStep.Target -> context.getString(R.string.rehearsal_target, step.slot + 1)

                is RehearsedStep.Attack -> step.cards.joinToString(", ", transform = ::text)
            }
        }
        val isUnsure = reason.steps.any { it !is RehearsedStep.Target && it !is RehearsedStep.Attack }
        val note = when {
            reason.steps.lastOrNull() is RehearsedStep.OrderChange -> context.getString(R.string.rehearsal_until_order)
            isUnsure -> context.getString(R.string.rehearsal_unsure)
            else -> null
        }

        return (listOf(context.getString(R.string.rehearsal_done)) + steps + listOfNotNull(note)).joinToString("\n")
    }

    private fun dailyMessage(reason: AiScript.ExitReason.DailyDone): String {
        val daily = reason.givenUp?.let { givenUp ->
            if (givenUp.isEmpty()) {
                context.getString(R.string.daily_done)
            } else {
                context.getString(R.string.daily_given_up, givenUp.joinToString(", ") { context.getString(it.title) })
            }
        }
        val weekly = reason.weekly?.let { left ->
            if (left.isEmpty()) {
                context.getString(R.string.weekly_done)
            } else {
                context.getString(R.string.weekly_left, left.joinToString(", ", transform = ::missionText))
            }
        }

        return listOfNotNull(daily, weekly).joinToString("\n")
    }

    private fun missionText(mission: WeeklyMission): String {
        val what = when (val goal = mission.goal) {
            is MissionGoal.EnemyTrait -> context.getString(R.string.weekly_enemies, goal.word)
            is MissionGoal.EnemyClass -> context.getString(R.string.weekly_enemies, goal.word)
            is MissionGoal.Servant -> context.getString(R.string.weekly_servant, goal.word)
            MissionGoal.Drops -> context.getString(R.string.weekly_drops)
            MissionGoal.All, null -> return context.getString(R.string.weekly_unknown)
        }

        return "$what ${mission.done}/${mission.wanted}"
    }

    private fun accountMessage(e: AiAccount.ExitException): String {
        val result = when (val reason = e.reason) {
            AiAccount.ExitReason.Done -> context.getString(R.string.account_done)

            AiAccount.ExitReason.Abort -> context.getString(R.string.script_exited)

            AiAccount.ExitReason.OtherServer -> context.getString(R.string.account_other_server)

            AiAccount.ExitReason.Filtered -> context.getString(R.string.account_filtered)

            AiAccount.ExitReason.OtherAccount -> context.getString(
                R.string.account_other_account,
                accountFiles.chosen.name,
            )

            is AiAccount.ExitReason.ScreenLost ->
                context.getString(R.string.ai_battle_screen_lost, reason.cause?.message)

            is AiAccount.ExitReason.Unreadable -> context.getString(R.string.account_unreadable, reason.cause?.message)

            is AiAccount.ExitReason.Unexpected -> unexpected(reason.cause)
        }
        val saved = e.saved.map {
            when (it) {
                AccountPart.Servants -> context.getString(R.string.account_servants, e.account.servants.size)

                AccountPart.CraftEssences ->
                    context.getString(R.string.account_ces, e.account.craftEssences.size)

                AccountPart.Items -> context.getString(R.string.account_items, e.account.items.size)

                AccountPart.MysticCodes ->
                    context.getString(R.string.account_mystic_codes, e.account.mysticCodes.size)
            }
        }
        val unclear = e.account.unclear.size.takeIf { it > 0 && e.saved.isNotEmpty() }
            ?.let { context.getString(R.string.account_unclear, it) }
        val at = context.getString(R.string.account_stopped_at, e.at)
            .takeIf { e.reason != AiAccount.ExitReason.Done && e.at.isNotEmpty() }

        val changes = e.changes.take(SHOWN_CHANGES).map(::changeText)
        val more = (e.changes.size - changes.size).takeIf { it > 0 }
            ?.let { context.getString(R.string.account_more_changes, it) }

        return (listOfNotNull(result, at) + saved + changes + listOfNotNull(more, unclear)).joinToString("\n")
    }

    /** "+ Merlin", or "Merlin: Level 80 → 90, NP 1 → 2" */
    private fun changeText(change: ServantChange): String {
        val name = accountFiles.catalog.servants[change.now.number]?.name ?: "No.${change.now.number}"
        if (change.before == null) return "+ $name"
        val steps = change.steps.joinToString { (kind, before, now) ->
            val what = when (kind) {
                ServantChange.Kind.Level -> R.string.account_change_level
                ServantChange.Kind.Np -> R.string.account_change_np
                ServantChange.Kind.Skills -> R.string.account_change_skills
                ServantChange.Kind.Appends -> R.string.account_change_appends
            }
            "${context.getString(what)} $before → $now"
        }

        return "$name: $steps"
    }

    private fun partyMessage(e: AiParty.ExitException): String {
        val problem = when (val reason = e.reason) {
            is AiParty.ExitReason.Done ->
                return context.getString(R.string.party_done, e.party, reason.cost.used, reason.cost.limit)

            // The game may still show changes that aren't saved
            AiParty.ExitReason.Abort -> return context.getString(R.string.party_stopped)

            AiParty.ExitReason.OtherServer -> context.getString(R.string.party_other_server)

            is AiParty.ExitReason.Refused -> when (reason.problem) {
                PartyProblem.NoParty -> context.getString(R.string.laplace_party_none)

                PartyProblem.NoSupportPlace -> context.getString(R.string.party_no_support, e.party)

                PartyProblem.TooFewServants -> context.getString(R.string.party_too_few)

                PartyProblem.TooExpensive -> context.getString(R.string.party_too_expensive)

                PartyProblem.NotInList -> accountFiles.catalog.run {
                    val card = servants[reason.number] ?: craftEssences[reason.number]
                    context.getString(R.string.party_not_in_list, card?.name ?: "No.${reason.number}")
                }
            }

            is AiParty.ExitReason.ScreenLost -> context.getString(R.string.ai_battle_screen_lost, reason.cause?.message)

            is AiParty.ExitReason.Unexpected -> unexpected(reason.cause)
        }

        return listOf(problem, context.getString(R.string.party_unchanged)).joinToString("\n")
    }

    private fun getEntryPoint(entryPoint: ScriptEntryPoint, laplace: LaplaceEntryPoint): EntryPoint =
        when (preferences.scriptMode) {
            ScriptModeEnum.Battle -> entryPoint.battle()

            ScriptModeEnum.AiBattle -> if (preferences.battleTimes == 1 || preferences.isRehearsal) {
                laplace.aiBattle()
            } else {
                laplace.aiFarm()
            }

            ScriptModeEnum.AiStory -> laplace.aiStory()

            ScriptModeEnum.AiFreeQuests -> laplace.aiFreeQuests()

            ScriptModeEnum.AiRaise -> laplace.aiRaise()

            ScriptModeEnum.AiInterludes -> laplace.aiInterludes()

            ScriptModeEnum.AiDaily -> laplace.aiDaily()

            ScriptModeEnum.AiAccount -> laplace.aiAccount()

            ScriptModeEnum.AiParty -> laplace.aiParty()

            ScriptModeEnum.FP -> entryPoint.fp()

            ScriptModeEnum.Lottery -> entryPoint.lottery()

            ScriptModeEnum.PresentBox -> entryPoint.giftBox()

            ScriptModeEnum.SupportImageMaker -> entryPoint.supportImageMaker()

            ScriptModeEnum.ServantLevel -> entryPoint.servantLevel()

            ScriptModeEnum.Skill -> entryPoint.skill()

            ScriptModeEnum.CraftEssence -> laplace.craftEssence()
        }

    enum class PauseAction {
        Pause,
        Resume,
        Toggle,
    }

    fun pause(action: PauseAction): Boolean {
        scriptState.let { state ->
            if (state is ScriptState.Started) {
                if (state.paused && action != PauseAction.Pause) {
                    uiStateHolder.uiState = ScriptRunnerUIState.Running
                    state.entryPoint.exitManager.resume()

                    state.paused = false

                    return true
                } else if (!state.paused && action != PauseAction.Resume) {
                    state.entryPoint.exitManager.pause()
                    uiStateHolder.uiState = ScriptRunnerUIState.Paused(state.entryPoint.pausedStatus())

                    state.paused = true

                    return true
                }
            }
        }

        return false
    }

    /**
     * Sets [IPreferences.gameServer] from the Game Server setting.
     *
     * @return false if the setting is auto-detect and no FGO app has been detected,
     * in which case the server is left unchanged.
     */
    private suspend fun updateGameServer(): Boolean {
        val server = prefsCore.gameServerRaw.get()

        if (server == PrefsCore.GAME_SERVER_AUTO_DETECT) {
            val detected = detectFgoServer()
                ?: return false

            Timber.d("Using auto-detected Game Server: $detected")
            preferences.gameServer = detected

            return true
        }

        preferences.gameServer =
            try {
                GameServers.deserialize(server)?.also {
                    Timber.d("Using Game Server: $it")
                } ?: GameServers.default
            } catch (e: Exception) {
                Timber.e(e, "Game Server: Falling back to NA")

                GameServers.default
            }

        return true
    }

    /**
     * The server of the FGO app in the foreground. With Shizuku this asks for the foreground app
     * right now; the accessibility service remembers the last FGO app it saw.
     */
    private suspend fun detectFgoServer(): GameServer? {
        if (!prefsCore.useShizuku.get()) {
            return TapperService.instance?.detectedFgoServer
        }

        // Waits for the binding off the main thread, which also covers a restarted Shizuku server
        val foregroundPackage = withContext(Dispatchers.IO) {
            try {
                shizukuConnection.call { it.foregroundPackage() }
            } catch (e: KnownException) {
                Timber.e(e, "Failed to get the foreground app from Shizuku")
                null
            }
        }

        return foregroundPackage?.let { GameServers.fromPackageName(it) }
    }

    fun startScript(context: Context, screenshotService: ScreenshotService, componentBuilder: ScriptComponentBuilder) {
        if (scriptState !is ScriptState.Stopped || !isStarting.compareAndSet(false, true)) {
            return
        }

        uiStateHolder.isPlayButtonEnabled = false

        scope.launch {
            val failure = try {
                prepareAndRun(context, screenshotService, componentBuilder)
            } finally {
                /*
                 * On success, scriptState is already Started by now and the script frees the
                 * resources when it exits. Otherwise, this is the only place that frees them, also
                 * when the service's scope was canceled.
                 */
                if (scriptState is ScriptState.Stopped) {
                    releaseRunResources()
                }
                isStarting.set(false)
            }

            // Shown after releasing the reservation, so Play works again while it's open
            failure?.let { messageBox.show(it.title, it.message) }
        }
    }

    private class StartFailure(val title: String, val message: String)

    /**
     * Prepares a run, lets the user pick the script and starts it.
     *
     * @return why the run couldn't start, or null if it started or the user canceled
     */
    private suspend fun prepareAndRun(
        context: Context,
        screenshotService: ScreenshotService,
        componentBuilder: ScriptComponentBuilder,
    ): StartFailure? {
        if (!updateGameServer()) {
            Timber.w("Game Server: auto-detect found no FGO app, not starting")

            uiStateHolder.isPlayButtonEnabled = true

            return StartFailure(
                context.getString(R.string.p_game_server),
                context.getString(
                    R.string.error_game_server_not_detected,
                    context.getString(R.string.settings),
                    context.getString(R.string.p_script_mode_battle),
                    context.getString(R.string.p_game_server),
                ),
            )
        }

        val scriptComponent = componentBuilder
            .screenshotService(screenshotService)
            .build()

        val hiltEntryPoint = EntryPoints.get(scriptComponent, ScriptEntryPoint::class.java)
        val laplace = EntryPoints.get(scriptComponent, LaplaceEntryPoint::class.java)

        // A fresh ScriptComponent comes with fresh resources; drop the previous ones first
        releaseRunResources()
        runResources = listOf(
            hiltEntryPoint.ocrService(),
            hiltEntryPoint.screenshotManager(),
            AutoCloseable(screenshotService::releaseBetweenRuns),
        )

        /*
         * Screen detection needs a screenshot, which can fail when the projection never
         * delivered a frame. Don't let that take the whole app down.
         */
        val detectedMode = try {
            hiltEntryPoint.autoDetect().get()
        } catch (e: Exception) {
            Timber.e(e, "Screen detection failed")

            val msg = e.displayMessage(context)

            uiStateHolder.isPlayButtonEnabled = true

            return StartFailure(context.getString(R.string.unexpected_error), msg)
        }

        val skillUpgradeState = hiltEntryPoint.skillUpgradeState()
        val resp = scriptPicker(context, detectedMode, skillUpgradeState)

        uiStateHolder.isPlayButtonEnabled = true
        launcherResponseHandler.handle(resp)
        if (resp is ScriptLauncherResponse.Skill) {
            skillUpgradeState.targetLevels = resp.targetLevels
        }

        if (resp !is ScriptLauncherResponse.Cancel) {
            delay(500.milliseconds)
            runEntryPoint(
                screenshotService = screenshotService,
                entryPointProvider = { getEntryPoint(hiltEntryPoint, laplace) },
                lostScreen = laplace.lostScreen(),
            )
        }

        return null
    }

    fun stopScript() {
        scriptState.let { state ->
            if (state is ScriptState.Started) {
                uiStateHolder.isPlayButtonEnabled = false
                scriptState = ScriptState.Stopping(state)
                state.entryPoint.stop()
            }
        }
    }

    private suspend fun runEntryPoint(
        screenshotService: ScreenshotService,
        entryPointProvider: () -> EntryPoint,
        lostScreen: LostScreen,
    ) {
        if (scriptState !is ScriptState.Stopped) {
            return
        }

        val recording = try {
            if (preferences.recordScreen) {
                withContext(Dispatchers.Main) {
                    screenshotService.startRecording()
                }
            } else {
                null
            }
        } catch (e: Exception) {
            val msg = context.getString(R.string.cannot_start_recording)
            Timber.e(e, msg)
            withContext(Dispatchers.Main) {
                Toast.makeText(service, "$msg: ${e.message}", Toast.LENGTH_SHORT).show()
            }

            null
        }

        val entryPoint = entryPointProvider().apply {
            scriptExitListener = {
                // Runs on the script's thread once it stopped using the resources, and also when
                // the service's scope was already canceled
                lostScreen.keep(it)
                releaseRunResources()
                onScriptExit(it)
            }
        }

        scriptState = ScriptState.Started(entryPoint, recording)
        accountFiles.isRunning = true
        accountFiles.isReading = entryPoint is AiAccount
        // It may change what the account has
        if (entryPoint !is AiAccount) accountFiles.memory.clear()
        mock.isPutting = entryPoint is AiParty
        uiStateHolder.uiState = ScriptRunnerUIState.Running

        if (recording != null) {
            uiStateHolder.isRecording = true
        }

        entryPoint.run()
    }

    private suspend fun scriptPicker(context: Context, detectedMode: ScriptModeEnum, skills: SkillUpgradeState) =
        withContext(Dispatchers.Main) {
            suspendCancellableCoroutine { continuation ->

                var dialog: DialogInterface? = null

                val composeView = FakedComposeView(context) {
                    WithMotion(prefsCore) {
                        LaplaceLauncher(
                            scriptMode = detectedMode,
                            onResponse = {
                                continuation.resume(it)
                                dialog?.dismiss()
                            },
                            prefs = preferences,
                            aiFiles = aiFiles,
                            accountFiles = accountFiles,
                            mock = mock,
                            skills = skills,
                            updates = updates,
                        )
                    }
                }

                dialog = showOverlaySheet(context, composeView.view) {
                    uiStateHolder.isPlayButtonEnabled = true
                    composeView.close()
                    try {
                        continuation.resume(ScriptLauncherResponse.Cancel)
                    } catch (e: IllegalStateException) {
                        // Ignore exception on resuming twice
                    }
                }
            }
        }

    fun showStatus(status: Exception) {
        if (status is AutoBattle.ExitException) {
            scope.launch { showBattleExit(service, status) }
        }
    }

    private companion object {
        /** How many servants the message after a scan names */
        const val SHOWN_CHANGES = 8
    }
}
