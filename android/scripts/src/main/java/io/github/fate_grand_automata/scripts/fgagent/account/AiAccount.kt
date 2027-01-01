package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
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
 * Each part is saved as soon as it is complete. If something in it can't be read for certain, it doesn't count as read. Only a
 * scan that opens every servant saves each of them on the way. If a scan of everything is stopped, the next one goes on with
 * the list that was open, see [ScanMemory].
 */
@ScriptScope
class AiAccount @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    private val scanner: AccountScanner,
    private val files: AccountFiles,
    private val button: RunButton,
) : EntryPoint(exitManager),
    HarnessApi by api {
    sealed class ExitReason(val cause: Exception? = null) {
        data object Done : ExitReason()
        data object Abort : ExitReason()

        /** The lists look different on the other servers. */
        data object OtherServer : ExitReason()
        data object OtherAccount : ExitReason()

        /** A filter hides cards from the list, and it could not be switched off */
        data object Filtered : ExitReason()
        class ScreenLost(cause: Exception) : ExitReason(cause)
        class Unreadable(cause: Exception) : ExitReason(cause)
        class Unexpected(cause: Exception) : ExitReason(cause)
    }

    /**
     * @param saved the parts that were read before it ended
     * @param at what was being read then, and for how long
     * @param changes who is new or has grown since the last scan
     */
    class ExitException(
        val reason: ExitReason,
        val saved: List<AccountPart>,
        val account: Account,
        val at: String,
        val changes: List<ServantChange>,
    ) : Exception(reason.cause)

    private val saved = mutableListOf<AccountPart>()
    private var at = ""

    override fun script(): Nothing {
        button.status = RunStatus(RunActivity.Account)
        val before = files.account()
        val reason = try {
            if (MenuFont.isKnown(prefs.gameServer)) {
                read(files.scan)
                ExitReason.Done
            } else {
                ExitReason.OtherServer
            }
        } catch (_: ScriptAbortException) {
            ExitReason.Abort
        } catch (_: OtherAccountException) {
            ExitReason.OtherAccount
        } catch (_: FilterException) {
            ExitReason.Filtered
        } catch (e: ScreenLostException) {
            ExitReason.ScreenLost(e)
        } catch (e: ScanException) {
            ExitReason.Unreadable(e)
        } catch (e: BattleSetupException) {
            ExitReason.Unreadable(e)
        } catch (e: Exception) {
            ExitReason.Unexpected(e)
        } finally {
            button.status = null
        }

        val account = files.account()
        throw ExitException(reason, saved, account, at, account.changesSince(before))
    }

    override fun pausedStatus() = null

    private fun read(scan: AccountScan) = scanner.showing(
        when (scan) {
            AccountScan.Everything -> AccountWalk.wholeLists(files.values) +
                listOf(AccountPart.CraftEssences, AccountPart.Items).count(files.values::reads)

            AccountScan.Changes -> if (files.account().isComplete(files.values)) {
                AccountWalk.servantLists(files.values)
            } else {
                AccountWalk.wholeLists(files.values)
            }

            AccountScan.Copies -> AccountWalk.wholeLists(files.values)

            // It isn't a list
            AccountScan.MysticCodes -> 0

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
        val memory = files.memory
        if (scan == AccountScan.Everything) memory.open(files.account()) else memory.clear()
        fun read(part: AccountPart, read: () -> Unit) {
            if (!files.values.reads(part)) return
            if (memory.has(part)) {
                val lists = if (part == AccountPart.Servants) AccountWalk.wholeLists(files.values) else 1
                repeat(lists) { button.scan?.skip(NAMES.getValue(part)) }
                return
            }
            read()
            saved += part
            if (scan == AccountScan.Everything) memory.add(part, files.account())
        }

        if (scan == AccountScan.Changes) {
            scanner.readChanges()
            saved += AccountPart.Servants
        }
        if (scan == AccountScan.Copies) {
            scanner.readServants(withCopies = true)
            saved += AccountPart.Servants
        }
        if (scan == AccountScan.Everything) read(AccountPart.Servants) { scanner.readServants(memory) }
        if (scan == AccountScan.CraftEssences || scan == AccountScan.Everything) {
            read(AccountPart.CraftEssences) {
                scanner.read(AccountPart.CraftEssences, AccountWalk::craftEssences, memory)
            }
        }
        if (scan == AccountScan.Items || scan == AccountScan.Everything) {
            read(AccountPart.Items) { scanner.read(AccountPart.Items, AccountWalk::items, memory) }
        }
        if ((scan == AccountScan.MysticCodes || scan == AccountScan.Everything) &&
            files.values.reads(AccountPart.MysticCodes)
        ) {
            scanner.readMysticCodes()
            saved += AccountPart.MysticCodes
        }
        memory.clear()
    }

    companion object {
        /** Lines of the log that say what is being read. The same as those of FGAgent. */
        const val MARK = "[스캔]"

        private val NAMES = mapOf(
            AccountPart.Servants to "서번트",
            AccountPart.CraftEssences to "개념예장",
            AccountPart.Items to "아이템과 QP",
        )
    }
}

internal fun accountReaders(files: AccountFiles, aiFiles: AiFiles, pictures: Pictures, server: GameServer) =
    AccountReaders.of(
        files.catalog,
        servants = aiFiles.faces,
        craftEssences = files.craftEssenceFaces,
        materials = files.materialFaces,
        pictures = { folder -> pictures.folder(folder).pixels() },
        itemPictures = pictures.folder("items", isColor = true).pixels(),
        codes = { pictures.folder("command_codes", isColor = true).pixels() },
        font = MenuFont.of(server),
    )

internal fun Map<String, Pattern>.pixels() = mapValues { (_, picture) -> picture.use(Pattern::pixels) }
