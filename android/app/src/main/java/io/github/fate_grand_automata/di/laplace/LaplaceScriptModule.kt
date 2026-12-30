package io.github.fate_grand_automata.di.laplace

import dagger.Binds
import dagger.Module
import dagger.hilt.InstallIn
import io.github.fate_grand_automata.di.script.ScriptComponent
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.RealHarnessApi
import io.github.lib_automata.dagger.ScriptScope

/** What Laplace needs for one run */
@Module
@InstallIn(ScriptComponent::class)
interface LaplaceScriptModule {
    @ScriptScope
    @Binds
    fun api(api: RealHarnessApi): HarnessApi

    @ScriptScope
    @Binds
    fun models(models: CurrentModels): Models
}
