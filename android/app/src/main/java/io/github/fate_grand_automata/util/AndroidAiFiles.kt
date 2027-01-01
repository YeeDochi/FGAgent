package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.data.GameParts
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.NetFiles
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetup
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.ModelVersions
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import timber.log.Timber
import java.io.File
import java.io.IOException
import java.io.InputStream
import javax.inject.Inject
import javax.inject.Singleton

/** @param key as [PrefsCore.models] has it */
data class ModelChoice(val key: String, val name: String)

/** Tells the user what to do about a model that can't be used. @param own `null` if it is [path] of the app */
private fun modelProblem(context: Context, path: String, own: AiModel?): String {
    val name = when (own) {
        AiModel.Battle -> R.string.laplace_model_laplace
        AiModel.Parties -> R.string.laplace_model_sheba
        AiModel.Growth -> R.string.laplace_model_trismegistus
        null -> return context.getString(R.string.ai_battle_broken_model, path)
    }

    return context.getString(R.string.ai_battle_broken_own_model, context.getString(name))
}

/**
 * The files of FGAgent. Those that can be replaced are in `Android/data/<app>/files/fgagent`:
 * - `battle.json`: what the screen doesn't show about a party or a quest, see [BattleSetup]
 * - those of [AiModel]: used instead of the models that come with the app
 * - `faces.bin`: faces of the servants instead of those in the app, for new servants
 * - `story/war_*.json`: battles of new chapters, or other ones instead of the file with the same name in the app
 */
@Singleton
class AndroidAiFiles @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val data: GameData,
    private val accounts: AccountBook,
    private val picks: ModelPicks,
) : AiFiles,
    ModelFiles by NetFiles(
        data::open,
        own = picks::own,
        chosen = picks::bundled,
        problem = { path, own -> modelProblem(context, path, own) },
    ),
    DeckFiles {
    private val parts get() = data.parts
    private val folder get() = aiFolder(context)
    private val setupFile get() = File(folder, "battle.json")

    /** Not for the user, and every account has its own */
    private val lastPartyFile get() = File(accounts.folder, "last_party.json")
    private val storyFolder get() = File(folder, "story").apply { mkdirs() }

    override val tables by data.made { parts.tables }

    override val faces by data.made {
        val added = File(folder, "faces.bin").takeIf { it.isFile }
        try {
            added?.let { FaceBook(it.readBytes()) } ?: parts.faces
        } catch (e: IllegalArgumentException) {
            throw BattleSetupException(
                context.getString(R.string.ai_battle_bad_faces, added?.name ?: GameParts.FACES),
                e,
            )
        }
    }

    private val modelBook by data.made { parts.modelBook }

    private val bundledVersions by data.made { BundledModel.entries.associateWith { nameOf(data.read(it.path)) } }

    private fun nameOf(model: ByteArray) =
        modelBook.find(model)?.text ?: context.getString(R.string.laplace_model_unknown)

    private fun nameOf(own: File) = context.getString(R.string.laplace_model_own, nameOf(own.readBytes()))

    private fun version(model: AiModel) =
        picks.own(model)?.let(::nameOf) ?: bundledVersions.getValue(picks.bundled(model))

    /** Reads the whole files, so it isn't for the main thread. */
    override val modelVersions
        get() = ModelVersions(version(AiModel.Battle), version(AiModel.Parties), version(AiModel.Growth))

    /** Between which models the user can choose, also not for the main thread */
    fun choices(model: AiModel) = BundledModel.of(model).map { ModelChoice(it.key, bundledVersions.getValue(it)) } +
        listOfNotNull(picks.added(model)?.let { ModelChoice(PrefsCore.OWN_MODEL, nameOf(it)) })

    /** Whether the user has put a file beside those of the app */
    fun hasOwn(model: AiModel) = picks.added(model) != null

    /** Which of the [choices] plays */
    fun chosen(model: AiModel) = picks.key(model)

    override val questLetters by data.made { parts.questLetters }

    override val battleNames by data.made { parts.battleNames }

    override val missions by data.made { parts.missions }

    override val deckBook by data.made { parts.deckBook }

    override val deckStories by data.made { parts.deckStories }

    override val sideQuests by data.made { parts.sideQuests }

    override val growthCosts by data.made { parts.growthCosts }

    /**
     * It plays from now on.
     *
     * @return what kind of model this is
     * @throws BattleSetupException if it is none of them. The one from before stays then.
     */
    fun useModel(open: () -> InputStream): AiModel {
        val new = File(folder, "model.part")
        try {
            open().use { from -> new.outputStream().use { from.copyTo(it) } }
            val kind = NetFiles.kindOf(new, open = data::open)
            picks.add(kind, new)

            return kind
        } catch (e: Exception) {
            // The runtime has its own exceptions for each way in which a file can be wrong
            throw BattleSetupException(context.getString(R.string.ai_battle_bad_model), e)
        } finally {
            new.delete()
        }
    }

    /** One of the app plays again, if this one did. */
    fun deleteOwn(model: AiModel) = picks.delete(model)

    /** It would get the party and the progress of the other one. */
    override fun checkAccount() {
        val account = try {
            File(accounts.folder, AndroidAccountFiles.FILE).takeIf { it.isFile }?.let { Account.parse(it.readText()) }
        } catch (e: IllegalArgumentException) {
            // The pages say that
            Timber.w(e, "The account is from another version of the app")
            null
        }
        if (account?.isOn(data.server) == false) {
            throw BattleSetupException(context.getString(R.string.account_other_game, accounts.chosen.name))
        }
    }

    override fun setup() = setupFile.takeIf { it.isFile }?.let { BattleSetup.parse(it.readText()) }

    override fun lastParty() = try {
        lastPartyFile.takeIf { it.isFile }?.let { BattleSetup.parse(it.readText()) }
    } catch (e: BattleSetupException) {
        Timber.w(e, "The last party is from another version of the app")
        null
    }

    override fun remember(party: BattleSetup) = lastPartyFile.writeText(party.toJson())

    override val storyBattles: List<StoryBattle>
        get() {
            // With the names of one server
            val parts = parts
            val known = data.names(GameParts.STORY).associateWith { name -> { parts.storyBattles(name) } }
            val added = storyFolder.listFiles { file -> file.extension == "json" }.orEmpty()
                .associate { file -> file.name to { StoryBattle.parse(file.readText()) } }

            return (known + added).toSortedMap().flatMap { (name, read) ->
                try {
                    read()
                } catch (e: IllegalArgumentException) {
                    throw BattleSetupException(context.getString(R.string.ai_battle_bad_story_file, name), e)
                } catch (e: IOException) {
                    throw BattleSetupException(context.getString(R.string.ai_battle_bad_story_file, name), e)
                }
            }
        }
}
