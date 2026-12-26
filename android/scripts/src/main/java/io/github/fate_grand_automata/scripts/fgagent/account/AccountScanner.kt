package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.lib_automata.dagger.ScriptScope
import java.util.concurrent.TimeUnit
import javax.inject.Inject

/** Reads parts of the account from the game and saves each as soon as it is complete. */
@ScriptScope
class AccountScanner @Inject constructor(
    api: IFgoAutomataApi,
    private val screen: LiveMenuScreen,
    private val files: AccountFiles,
    private val aiFiles: AiFiles,
    private val button: RunButton,
) : IFgoAutomataApi by api {
    val readers by lazy { accountReaders(files, aiFiles, images) }

    /**
     * Shows next to our button how far everything that [run] reads is.
     *
     * @param lists how many it reads
     */
    fun <T> showing(lists: Int, run: () -> T): T {
        button.scan = ScanReport(lists, ::say)
        try {
            return run()
        } finally {
            button.scan = null
        }
    }

    fun read(part: AccountPart, read: AccountWalk.() -> Account) {
        val report = button.scan ?: return showing(lists = 0) { read(part, read) }
        val account = AccountWalk(screen, readers, files.account(), report).read()
        val now = TimeUnit.MILLISECONDS.toSeconds(System.currentTimeMillis())

        files.save(account.copy(readAt = account.readAt + (part to now)))
    }

    /** Servants that are new or were raised, or all of them if they were never read */
    fun readChanges() {
        if (button.scan == null) return showing(AccountWalk.SERVANT_LISTS) { readChanges() }

        read(AccountPart.Servants, if (files.account().isComplete) AccountWalk::changes else AccountWalk::servants)
    }

    private fun say(text: String) = messages.log(ScriptLog.FgAgent("${AiAccount.MARK} $text"))
}
