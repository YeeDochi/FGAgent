package io.github.fate_grand_automata.di.laplace

import dagger.Binds
import dagger.Module
import dagger.hilt.InstallIn
import dagger.hilt.android.components.ServiceComponent
import dagger.hilt.android.scopes.ServiceScoped
import io.github.fate_grand_automata.runner.LaplaceTalk
import io.github.fate_grand_automata.scripts.fgagent.RunTalk

/** What Laplace needs while its button is on the screen */
@Module
@InstallIn(ServiceComponent::class)
interface LaplaceServiceModule {
    @ServiceScoped
    @Binds
    fun bindTalk(talk: LaplaceTalk): RunTalk
}
