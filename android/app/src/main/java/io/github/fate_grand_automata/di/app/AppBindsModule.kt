package io.github.fate_grand_automata.di.app

import dagger.Binds
import dagger.Module
import dagger.hilt.InstallIn
import dagger.hilt.components.SingletonComponent
import io.github.fate_grand_automata.IStorageProvider
import io.github.fate_grand_automata.prefs.PreferencesImpl
import io.github.fate_grand_automata.runner.OverlayButton
import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.party.PartyRequest
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.ImageLoader
import io.github.fate_grand_automata.util.StorageProvider
import javax.inject.Singleton

@Module
@InstallIn(SingletonComponent::class)
interface AppBindsModule {
    @Singleton
    @Binds
    fun bindImageLoader(imageLoader: ImageLoader): IImageLoader

    @Singleton
    @Binds
    fun bindPrefs(prefs: PreferencesImpl): IPreferences

    @Singleton
    @Binds
    fun bindStorageProvider(storageProvider: StorageProvider): IStorageProvider

    @Singleton
    @Binds
    fun bindAiFiles(aiFiles: AndroidAiFiles): AiFiles

    @Singleton
    @Binds
    fun bindDeckFiles(aiFiles: AndroidAiFiles): DeckFiles

    @Singleton
    @Binds
    fun bindAccountFiles(accountFiles: AndroidAccountFiles): AccountFiles

    @Singleton
    @Binds
    fun bindPartyRequest(mock: MockBattle): PartyRequest

    @Binds
    fun bindRunButton(button: OverlayButton): RunButton
}
