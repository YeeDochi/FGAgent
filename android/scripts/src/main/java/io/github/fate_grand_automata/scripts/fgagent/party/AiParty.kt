package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.accountReaders
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.ScriptAbortException
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** Puts the recommended party into one of the parties of the game. See [PartyWalk] for the way. */
@ScriptScope
class AiParty @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val files: AccountFiles,
    private val aiFiles: AiFiles,
    private val request: PartyRequest,
    private val shown: ShownPartyReader,
    private val button: RunButton,
) : EntryPoint(exitManager),
    HarnessApi by api {
    sealed class ExitReason(val cause: Exception? = null) {
        class Done(val cost: PartyCost) : ExitReason()
        data object Abort : ExitReason()

        /** The lists look different on the other servers. */
        data object OtherServer : ExitReason()

        /** Nothing was changed in the game. */
        class Refused(val problem: PartyProblem, val number: Int?) : ExitReason()
        class ScreenLost(cause: Exception) : ExitReason(cause)
        class Unexpected(cause: Exception) : ExitReason(cause)
    }

    /** @param party which one it was about, from 1 */
    class ExitException(val reason: ExitReason, val party: Int) : Exception(reason.cause)

    override fun script(): Nothing {
        val party = request.number
        button.status = RunStatus(RunActivity.Party)
        val reason = try {
            if (MenuFont.isKnown(prefs.gameServer)) {
                var members = emptyList<PartyMember>()
                val cost = walk().put(party) { limit ->
                    (request.members(limit) ?: throw PartyException(PartyProblem.NoParty)).also { members = it }
                }
                // Otherwise the story would take the one from before for the party of now, and put that in again
                files.setStoryParty(party, members)
                ExitReason.Done(cost)
            } else {
                ExitReason.OtherServer
            }
        } catch (_: ScriptAbortException) {
            ExitReason.Abort
        } catch (e: PartyException) {
            ExitReason.Refused(e.problem, e.number)
        } catch (e: ScreenLostException) {
            ExitReason.ScreenLost(e)
        } catch (e: Exception) {
            ExitReason.Unexpected(e)
        } finally {
            button.status = null
        }

        throw ExitException(reason, party)
    }

    override fun pausedStatus() = null

    private fun walk() = PartyWalk(
        screen,
        PartyReaders.of(
            accountReaders(files, aiFiles, pictures, prefs.gameServer),
            pictures.folder("item_digits").pixels(),
            shown = shown,
        ),
        PartyCosts(files.catalog),
    ) { talk.say("$MARK $it") }

    companion object {
        /** Lines of the log that say how far it is. The same as those of FGAgent. */
        const val MARK = "[편성]"
    }
}
