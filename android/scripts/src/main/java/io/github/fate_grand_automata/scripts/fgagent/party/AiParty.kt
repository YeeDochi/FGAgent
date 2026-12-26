package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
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
    api: IFgoAutomataApi,
    private val screen: LiveMenuScreen,
    private val files: AccountFiles,
    private val aiFiles: AiFiles,
    private val request: PartyRequest,
    private val shown: ShownPartyReader,
) : EntryPoint(exitManager),
    IFgoAutomataApi by api {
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
        val reason = try {
            if (prefs.gameServer is GameServer.Kr) {
                ExitReason.Done(walk().put(party) { request.members(it) ?: throw PartyException(PartyProblem.NoParty) })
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
        }

        throw ExitException(reason, party)
    }

    override fun pausedStatus() = null

    private fun walk() = PartyWalk(
        screen,
        PartyReaders.of(
            accountReaders(files, aiFiles, images),
            images.loadPictures("item_digits").pixels(),
            shown = shown,
        ),
        PartyCosts(files.catalog),
    ) { messages.log(ScriptLog.FgAgent("$MARK $it")) }

    companion object {
        /** Lines of the log that say how far it is. The same as those of FGAgent. */
        const val MARK = "[편성]"
    }
}
