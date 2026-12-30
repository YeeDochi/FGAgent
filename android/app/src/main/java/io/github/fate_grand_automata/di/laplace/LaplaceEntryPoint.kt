package io.github.fate_grand_automata.di.laplace

import dagger.hilt.EntryPoint
import dagger.hilt.InstallIn
import io.github.fate_grand_automata.di.script.ScriptComponent
import io.github.fate_grand_automata.scripts.entrypoints.AutoCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.AiBattle
import io.github.fate_grand_automata.scripts.fgagent.AiDaily
import io.github.fate_grand_automata.scripts.fgagent.AiFarm
import io.github.fate_grand_automata.scripts.fgagent.AiFreeQuests
import io.github.fate_grand_automata.scripts.fgagent.AiInterludes
import io.github.fate_grand_automata.scripts.fgagent.AiRaise
import io.github.fate_grand_automata.scripts.fgagent.AiStory
import io.github.fate_grand_automata.scripts.fgagent.LostScreen
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount
import io.github.fate_grand_automata.scripts.fgagent.party.AiParty

/** The scripts of Laplace. Those of FGA are in its `ScriptEntryPoint`. */
@EntryPoint
@InstallIn(ScriptComponent::class)
interface LaplaceEntryPoint {
    fun aiBattle(): AiBattle
    fun aiFarm(): AiFarm
    fun aiStory(): AiStory
    fun aiFreeQuests(): AiFreeQuests
    fun aiRaise(): AiRaise
    fun aiInterludes(): AiInterludes
    fun aiDaily(): AiDaily
    fun aiAccount(): AiAccount
    fun aiParty(): AiParty
    fun craftEssence(): AutoCraftEssence
    fun lostScreen(): LostScreen
}
