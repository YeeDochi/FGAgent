package io.github.fate_grand_automata.util

import assertk.assertThat
import assertk.assertions.isEqualTo
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.scripts.fgagent.BattleReads
import io.github.fate_grand_automata.scripts.fgagent.BattleValue
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import java.io.File
import java.util.Properties
import kotlin.test.Test

/** `laplace.read.*` in `gradle.properties` and what the app makes of it */
class AccountSwitchesTest {
    private val switches = Properties().apply { File("../gradle.properties").reader().use(::load) }
        .mapKeys { "${it.key}" }.filterKeys { it.startsWith(PREFIX) }.mapKeys { it.key.removePrefix(PREFIX) }

    @Test
    fun thereIsOneForEachValue() {
        assertThat(switches.keys).isEqualTo(
            (AccountValue.entries.map { it.key } + BattleValue.entries.map { "battle.${it.key}" }).toSet(),
        )
    }

    /** A misspelled one would stop the app. */
    @Test
    fun theAppKnowsThoseOfThisBuild() {
        assertThat(AccountValue.allBut(BuildConfig.ACCOUNT_NOT_READ).size)
            .isEqualTo(AccountValue.entries.size - BuildConfig.ACCOUNT_NOT_READ.split(",").count { it.isNotEmpty() })
    }

    private companion object {
        const val PREFIX = "laplace.read."
    }

    @Test
    fun `the build knows every switch of a battle`() {
        val off = BuildConfig.BATTLE_NOT_READ.split(",").filter { it.isNotEmpty() }
        val reads = BattleReads.allBut(BuildConfig.BATTLE_NOT_READ)

        assertThat(BattleValue.entries.filter { it !in reads }.map { it.key }.toSet()).isEqualTo(off.toSet())
    }
}
