package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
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
) : IFgoAutomataApi by api {
    val readers by lazy { accountReaders(files, aiFiles, images) }

    fun read(part: AccountPart, read: AccountWalk.() -> Account) {
        val account = AccountWalk(screen, readers, files.account(), ::say).read()
        val now = TimeUnit.MILLISECONDS.toSeconds(System.currentTimeMillis())

        files.save(account.copy(readAt = account.readAt + (part to now)))
    }

    /** Servants that are new or were raised, or all of them if they were never read */
    fun readChanges() =
        read(AccountPart.Servants, if (files.account().isComplete) AccountWalk::changes else AccountWalk::servants)

    private fun say(text: String) = messages.log(ScriptLog.FgAgent("${AiAccount.MARK} $text"))
}
