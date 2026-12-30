package io.github.fate_grand_automata.di.laplace

import android.content.Context
import dagger.Binds
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefMaker
import io.github.fate_grand_automata.runner.OverlayButton
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleReads
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.ScreenAlbum
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.party.PartyRequest
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.KeptScreens
import io.github.fate_grand_automata.util.LaplacePictures
import timber.log.Timber
import javax.inject.Singleton

/** What Laplace needs for as long as the app lives. FGA has its own modules beside it. */
@Module
@InstallIn(SingletonComponent::class)
interface LaplaceModule {
    @Singleton
    @Binds
    fun bindAiFiles(aiFiles: AndroidAiFiles): AiFiles

    @Singleton
    @Binds
    fun bindModelFiles(aiFiles: AndroidAiFiles): ModelFiles

    @Singleton
    @Binds
    fun bindDeckFiles(aiFiles: AndroidAiFiles): DeckFiles

    @Singleton
    @Binds
    fun bindAccountFiles(accountFiles: AndroidAccountFiles): AccountFiles

    @Singleton
    @Binds
    fun bindPartyRequest(mock: MockBattle): PartyRequest

    @Singleton
    @Binds
    fun bindScreenAlbum(screens: KeptScreens): ScreenAlbum

    @Singleton
    @Binds
    fun bindPictures(pictures: LaplacePictures): Pictures

    @Binds
    fun bindRunButton(button: OverlayButton): RunButton

    companion object {
        @Provides
        fun provideBattleReads() = BattleReads.allBut(BuildConfig.BATTLE_NOT_READ)

        /** An account from before there were several lies in the settings of FGA */
        @Singleton
        @Provides
        fun provideAccountBook(@ApplicationContext context: Context, maker: PrefMaker) =
            AccountBook(context.filesDir) { maker.prefs.all }.apply {
                problem?.let { Timber.e(it, "The account stays at its old place") }
            }
    }
}
