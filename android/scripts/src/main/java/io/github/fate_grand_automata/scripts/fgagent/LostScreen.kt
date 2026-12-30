package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.entrypoints.AutoCraftEssence
import io.github.fate_grand_automata.scripts.entrypoints.AutoFriendGacha
import io.github.fate_grand_automata.scripts.entrypoints.AutoGiftBox
import io.github.fate_grand_automata.scripts.entrypoints.AutoLottery
import io.github.fate_grand_automata.scripts.entrypoints.AutoServantLevel
import io.github.fate_grand_automata.scripts.entrypoints.AutoSkillUpgrade
import io.github.fate_grand_automata.scripts.entrypoints.SupportImageMaker
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount
import io.github.fate_grand_automata.scripts.fgagent.party.AiParty
import io.github.lib_automata.Pattern
import io.github.lib_automata.ScreenshotService
import io.github.lib_automata.ScriptAbortException
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** Pictures of screens at which a run did not get on. They show an account, so they stay on the phone. */
interface ScreenAlbum {
    /**
     * Only the newest ones are kept.
     *
     * @param run the kind of it
     * @return the name of the file
     */
    fun keep(picture: Pattern, run: String): String
}

/**
 * Whether the run has ended at a screen that it does not know or could not read, or by a mistake of ours. A picture shows what has
 * to be repaired then.
 */
internal val Exception.isStuck: Boolean
    get() = when (this) {
        is ScriptAbortException -> false

        is AiScript.ExitException -> when (reason) {
            is AiScript.ExitReason.ScreenLost, is AiScript.ExitReason.Unreadable, is AiScript.ExitReason.Unexpected,
            AiScript.ExitReason.NoSupport, AiScript.ExitReason.NoStoryQuest, AiScript.ExitReason.NoDailyQuest,
            AiScript.ExitReason.RaisingFailed,
            -> true

            else -> false
        }

        is AiAccount.ExitException ->
            reason is AiAccount.ExitReason.ScreenLost || reason is AiAccount.ExitReason.Unreadable ||
                reason is AiAccount.ExitReason.Unexpected

        is AiParty.ExitException ->
            reason is AiParty.ExitReason.ScreenLost || reason is AiParty.ExitReason.Unexpected

        is AutoBattle.ExitException -> reason is AutoBattle.ExitReason.Unexpected

        is AutoServantLevel.ExitException -> reason is AutoServantLevel.ExitReason.Unexpected

        is AutoSkillUpgrade.ExitException -> reason is AutoSkillUpgrade.ExitReason.Unexpected

        is AutoCraftEssence.ExitException, is AutoFriendGacha.ExitException, is AutoGiftBox.ExitException,
        is AutoLottery.ExitException, is SupportImageMaker.ExitException,
        -> false

        // The others have no reason of their own for it
        else -> true
    }

/** Keeps what the screen shows when a run ends there, see [isStuck]. */
@ScriptScope
class LostScreen @Inject constructor(
    api: HarnessApi,
    private val screenshots: ScreenshotService,
    private val album: ScreenAlbum,
) : HarnessApi by api {
    /** To be called on the thread of the run, before its resources are released. It never fails. */
    fun keep(e: Exception) {
        if (!e.isStuck) return
        try {
            (e.cause ?: e).let { cause ->
                val at = cause.stackTrace.firstOrNull { "fate_grand_automata" in it.className }
                log("$cause${at?.let { " (${it.fileName}:${it.lineNumber})" }.orEmpty()}")
            }
            useColor { screenshots.takeScreenshot().copy() }.use {
                log("The screen was kept as ${album.keep(it, prefs.scriptMode.name)}")
            }
        } catch (problem: Exception) {
            log("The screen could not be kept: $problem")
        }
    }

    private fun log(text: String) = talk.say(text)
}
