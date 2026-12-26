package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Pattern
import io.github.lib_automata.ScriptAbortException
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Reads what the player has from the lists of the game: servants, Craft Essences and items. See [AccountWalk] for the way.
 *
 * Each part is saved as soon as it is complete. If something in it can't be read for certain, nothing of it is saved.
 */
@ScriptScope
class AiAccount @Inject constructor(
    exitManager: ExitManager,
    api: IFgoAutomataApi,
    private val scanner: AccountScanner,
    private val files: AccountFiles,
    private val button: RunButton,
) : EntryPoint(exitManager),
    IFgoAutomataApi by api {
    sealed class ExitReason(val cause: Exception? = null) {
        data object Done : ExitReason()
        data object Abort : ExitReason()

        /** The lists look different on the other servers. */
        data object OtherServer : ExitReason()
        data object OtherAccount : ExitReason()
        class ScreenLost(cause: Exception) : ExitReason(cause)
        class Unreadable(cause: Exception) : ExitReason(cause)
        class Unexpected(cause: Exception) : ExitReason(cause)
    }

    /**
     * @param saved the parts that were read before it ended
     * @param at what was being read then, and for how long
     */
    class ExitException(val reason: ExitReason, val saved: List<AccountPart>, val account: Account, val at: String) :
        Exception(reason.cause)

    private val saved = mutableListOf<AccountPart>()
    private var at = ""

    override fun script(): Nothing {
        val reason = try {
            if (prefs.gameServer is GameServer.Kr) {
                read(files.scan)
                ExitReason.Done
            } else {
                ExitReason.OtherServer
            }
        } catch (_: ScriptAbortException) {
            ExitReason.Abort
        } catch (_: OtherAccountException) {
            ExitReason.OtherAccount
        } catch (e: ScreenLostException) {
            ExitReason.ScreenLost(e)
        } catch (e: ScanException) {
            ExitReason.Unreadable(e)
        } catch (e: BattleSetupException) {
            ExitReason.Unreadable(e)
        } catch (e: Exception) {
            ExitReason.Unexpected(e)
        }

        throw ExitException(reason, saved, files.account(), at)
    }

    override fun pausedStatus() = null

    private fun read(scan: AccountScan) = scanner.showing(
        when (scan) {
            AccountScan.Everything -> AccountWalk.SERVANT_LISTS + 2
            AccountScan.Changes -> AccountWalk.SERVANT_LISTS
            else -> 1
        },
    ) {
        try {
            readParts(scan)
        } catch (e: Exception) {
            button.scan?.let {
                at = it.text(isOver = true)
                it.log()
            }
            throw e
        }
    }

    private fun readParts(scan: AccountScan) {
        fun read(part: AccountPart, read: AccountWalk.() -> Account) {
            scanner.read(part, read)
            saved += part
        }

        if (scan == AccountScan.Changes) {
            scanner.readChanges()
            saved += AccountPart.Servants
        }
        if (scan == AccountScan.Everything) read(AccountPart.Servants, AccountWalk::servants)
        if (scan == AccountScan.CraftEssences || scan == AccountScan.Everything) {
            read(AccountPart.CraftEssences, AccountWalk::craftEssences)
        }
        if (scan == AccountScan.Items || scan == AccountScan.Everything) read(AccountPart.Items, AccountWalk::items)
    }

    companion object {
        /** Lines of the log that say what is being read. The same as those of FGAgent. */
        const val MARK = "[스캔]"
    }
}

internal fun accountReaders(files: AccountFiles, aiFiles: AiFiles, images: IImageLoader) = AccountReaders.of(
    files.catalog,
    servants = aiFiles.faces,
    craftEssences = files.craftEssenceFaces,
    materials = files.materialFaces,
    pictures = { folder -> images.loadPictures(folder).pixels() },
    itemPictures = images.loadPictures("items", isColor = true).pixels(),
)

internal fun Map<String, Pattern>.pixels() = mapValues { (_, picture) -> picture.use(Pattern::pixels) }
