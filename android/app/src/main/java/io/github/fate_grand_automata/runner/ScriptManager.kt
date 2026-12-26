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
import io.github.fate_grand_automata.di.script.ScriptComponent
import io.github.fate_grand_automata.di.script.ScriptComponentBuilder
import io.github.fate_grand_automata.di.script.ScriptEntryPoint
import io.github.fate_grand_automata.di.service.ServiceCoroutineScope
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.entrypoints.AutoCEBomb
import io.github.fate_grand_automata.scripts.entrypoints.AutoFriendGacha
import io.github.fate_grand_automata.scripts.entrypoints.AutoGiftBox
import io.github.fate_grand_automata.scripts.entrypoints.AutoLottery
import io.github.fate_grand_automata.scripts.entrypoints.AutoServantLevel
import io.github.fate_grand_automata.scripts.entrypoints.AutoSkillUpgrade
import io.github.fate_grand_automata.scripts.entrypoints.SupportImageMaker
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.AiScript
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount
import io.github.fate_grand_automata.scripts.fgagent.party.AiParty
import io.github.fate_grand_automata.scripts.fgagent.party.PartyProblem
import io.github.fate_grand_automata.scripts.models.SkillUpgradeState
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.safety.SafetyRules
import io.github.fate_grand_automata.shizuku.ShizukuConnection
import io.github.fate_grand_automata.ui.exit.BattleExit
import io.github.fate_grand_automata.ui.exit.SkillExit
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.ui.launcher.ScriptLauncher
import io.github.fate_grand_automata.ui.launcher.ScriptLauncherResponse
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
    private val aiFiles: AiFiles,
    private val accountFiles: AndroidAccountFiles,
    private val mock: MockBattle,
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

    private suspend fun showSkillExit(context: Context, exception: AutoSkillUpgrade.ExitException) =
        showExitDialog(context) { onClose ->
            SkillExit(
                exception = exception,
                onClose = onClose,
                onCopy = { clipboardManager.set(context, exception) },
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

    private fun onScriptExit(e: Exception) = scope.launch {
        uiStateHolder.uiState = ScriptRunnerUIState.Idle
        uiStateHolder.isPlayButtonEnabled = false
        imageLoader.clearSupportCache()
        accountFiles.isReading = false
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
                        context.getString(R.string.servant_enhancement_perform_ascension_failed)
                }
                messageBox.show(scriptExitedString, msg)
            }

            is AutoSkillUpgrade.ExitException -> {
                if (e.reason !is AutoSkillUpgrade.ExitReason.Abort) {
                    messages.notify(scriptExitedString)
                }

                showSkillExit(service, e)
            }

            is ScriptAbortException -> {
                // user aborted. do nothing
            }

            is AutoCEBomb.ExitException -> {
                val msg = when (e.reason) {
                    AutoCEBomb.ExitReason.NoSuitableTargetCEFound -> context.getString(
                        R.string.error_no_suitable_target_ce_found,
                    )
                }

                messages.notify(msg)
                messageBox.show(scriptExitedString, msg)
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

    private fun aiMessage(e: AiScript.ExitException): String {
        val result = when (val reason = e.reason) {
            AiScript.ExitReason.Won -> context.getString(R.string.ai_battle_won, e.turns)

            AiScript.ExitReason.Defeated -> context.getString(R.string.ai_battle_defeated)

            AiScript.ExitReason.TooManyTurns -> context.getString(R.string.ai_battle_too_many_turns)

            AiScript.ExitReason.Abort -> context.getString(R.string.script_exited)

            AiScript.ExitReason.NoSupport -> context.getString(R.string.ai_battle_no_support)

            AiScript.ExitReason.OutOfAp -> context.getString(R.string.ai_story_out_of_ap)

            AiScript.ExitReason.InventoryFull -> context.getString(R.string.ai_story_inventory_full)

            AiScript.ExitReason.NoStoryQuest -> context.getString(R.string.ai_story_no_quest)

            AiScript.ExitReason.TooHard -> context.getString(R.string.ai_story_too_hard)

            AiScript.ExitReason.RaisingNotAllowed -> context.getString(R.string.ai_story_raising_not_allowed)

            AiScript.ExitReason.RaisingFailed -> context.getString(R.string.ai_story_raising_failed)

            AiScript.ExitReason.NoDailyQuest -> context.getString(R.string.ai_story_no_daily_quest)

            is AiScript.ExitReason.NotReady -> context.getString(R.string.ai_battle_not_ready, reason.cause?.message)

            is AiScript.ExitReason.ScreenLost ->
                context.getString(R.string.ai_battle_screen_lost, reason.cause?.message)

            is AiScript.ExitReason.Unreadable -> context.getString(R.string.account_unreadable, reason.cause?.message)

            is AiScript.ExitReason.Unexpected -> context.getString(R.string.unexpected_error)
        }
        // Only the message for one battle has its turns in it already
        val total = context.getString(R.string.ai_battle_total, e.wins, e.turns)
            .takeIf { e.turns > 0 && e.reason != AiScript.ExitReason.Won }
        val fallback = e.fallbackTurns.takeIf { it > 0 }?.let { context.getString(R.string.ai_battle_fallback, it) }
        val story = e.storyBattle?.let { context.getString(R.string.ai_battle_story, it.name) }

        val comebacks = with(e.comebacks) {
            listOfNotNull(
                context.getString(R.string.ai_story_comebacks, defeats, raises, dailyQuests).takeIf { defeats > 0 },
                context.getString(R.string.ai_story_summons, summons, quartzSummons)
                    .takeIf { summons + quartzSummons > 0 },
            ).joinToString("\n").ifEmpty { null }
        }

        return listOfNotNull(story, result, total, comebacks, fallback).joinToString("\n")
    }

    private fun accountMessage(e: AiAccount.ExitException): String {
        val result = when (val reason = e.reason) {
            AiAccount.ExitReason.Done -> context.getString(R.string.account_done)

            AiAccount.ExitReason.Abort -> context.getString(R.string.script_exited)

            AiAccount.ExitReason.OtherServer -> context.getString(R.string.account_other_server)

            AiAccount.ExitReason.OtherAccount -> context.getString(R.string.account_other_account)

            is AiAccount.ExitReason.ScreenLost ->
                context.getString(R.string.ai_battle_screen_lost, reason.cause?.message)

            is AiAccount.ExitReason.Unreadable -> context.getString(R.string.account_unreadable, reason.cause?.message)

            is AiAccount.ExitReason.Unexpected -> context.getString(R.string.unexpected_error)
        }
        val saved = e.saved.map {
            when (it) {
                AccountPart.Servants -> context.getString(R.string.account_servants, e.account.servants.size)

                AccountPart.CraftEssences ->
                    context.getString(R.string.account_ces, e.account.craftEssences.size)

                AccountPart.Items -> context.getString(R.string.account_items, e.account.items.size)
            }
        }
        val at = context.getString(R.string.account_stopped_at, e.at)
            .takeIf { e.reason != AiAccount.ExitReason.Done && e.at.isNotEmpty() }

        return (listOfNotNull(result, at) + saved).joinToString("\n")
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

            is AiParty.ExitReason.Unexpected -> context.getString(R.string.unexpected_error)
        }

        return listOf(problem, context.getString(R.string.party_unchanged)).joinToString("\n")
    }

    private fun getEntryPoint(entryPoint: ScriptEntryPoint): EntryPoint = when (preferences.scriptMode) {
        ScriptModeEnum.Battle -> entryPoint.battle()

        ScriptModeEnum.AiBattle -> entryPoint.aiBattle()

        ScriptModeEnum.AiStory -> entryPoint.aiStory()

        ScriptModeEnum.AiAccount -> entryPoint.aiAccount()

        ScriptModeEnum.AiParty -> entryPoint.aiParty()

        ScriptModeEnum.FP -> entryPoint.fp()

        ScriptModeEnum.Lottery -> entryPoint.lottery()

        ScriptModeEnum.PresentBox -> entryPoint.giftBox()

        ScriptModeEnum.SupportImageMaker -> entryPoint.supportImageMaker()

        ScriptModeEnum.CEBomb, ScriptModeEnum.ServantLevel, ScriptModeEnum.Skill ->
            SafetyRules.forbidden("enhancing with ${preferences.scriptMode}")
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

        if (detectedMode in SafetyRules.blockedModes) {
            uiStateHolder.isPlayButtonEnabled = true

            return StartFailure(
                context.getString(R.string.safety_title),
                context.getString(R.string.safety_enhancement),
            )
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
                entryPointProvider = { getEntryPoint(hiltEntryPoint) },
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

    private suspend fun runEntryPoint(screenshotService: ScreenshotService, entryPointProvider: () -> EntryPoint) {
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
                releaseRunResources()
                onScriptExit(it)
            }
        }

        scriptState = ScriptState.Started(entryPoint, recording)
        accountFiles.isReading = entryPoint is AiAccount
        mock.isPutting = entryPoint is AiParty
        uiStateHolder.uiState = ScriptRunnerUIState.Running

        if (recording != null) {
            uiStateHolder.isRecording = true
        }

        entryPoint.run()
    }

    private suspend fun scriptPicker(
        context: Context,
        detectedMode: ScriptModeEnum,
        skillUpgradeState: SkillUpgradeState,
    ) = withContext(Dispatchers.Main) {
        suspendCancellableCoroutine { continuation ->

            var dialog: DialogInterface? = null

            val composeView = FakedComposeView(context) {
                ScriptLauncher(
                    scriptMode = detectedMode,
                    onResponse = {
                        continuation.resume(it)
                        dialog?.dismiss()
                    },
                    prefs = preferences,
                    prefsCore = prefsCore,
                    skillUpgradeState = skillUpgradeState,
                    aiFiles = aiFiles,
                    accountFiles = accountFiles,
                    mock = mock,
                )
            }

            dialog = showOverlayDialog(context) {
                setView(composeView.view)

                setOnDismissListener {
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
    }

    fun showStatus(status: Exception) {
        if (status is AutoBattle.ExitException) {
            scope.launch { showBattleExit(service, status) }
        }
    }
}
