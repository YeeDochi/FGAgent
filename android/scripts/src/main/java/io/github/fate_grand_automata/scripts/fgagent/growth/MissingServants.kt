package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Whom the game did not have as the account says. For the rest of the run nobody is asked to raise them or to put them into a
 * party. Otherwise the same one would be named again and again, and nobody else would be raised or fight.
 *
 * In the saved account they stay, as a filter may only hide them.
 */
@ScriptScope
class MissingServants @Inject constructor(private val accounts: AccountFiles) {
    /** By collection number. The lists of the game are searched for these two only, so nothing else makes it worth another look. */
    private val levels = mutableMapOf<Int, Int>()

    fun note(servant: OwnedServant) {
        levels[servant.number] = servant.level
    }

    /**
     * The account without them. Whose level was read differently since is back in it.
     *
     * @param besides who is in it anyway, by collection number
     */
    fun present(besides: Set<Int> = emptySet()): Account = accounts.account().run {
        copy(servants = servants.filter { levels[it.number] != it.level || it.number in besides })
    }
}
