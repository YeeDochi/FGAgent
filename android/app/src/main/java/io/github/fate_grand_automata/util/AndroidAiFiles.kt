package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.scripts.ai.OnnxBattlePolicy
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetup
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckNet
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStories
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthNet
import timber.log.Timber
import java.io.File
import java.io.IOException
import java.io.InputStream
import javax.inject.Inject
import javax.inject.Singleton

/** The models that can be replaced */
enum class AiModel(internal val file: String) {
    /** Laplace, for the battles */
    Battle("model.onnx"),

    /** Sheba, for the parties */
    Parties("party_model.onnx"),
}

/**
 * The files of FGAgent. Those that can be replaced are in `Android/data/<app>/files/fgagent`:
 * - `battle.json`: what the screen doesn't show about a party or a quest, see [BattleSetup]
 * - `model.onnx`: plays instead of the model that comes with the app
 * - `party_model.onnx`: the same for the model that chooses parties
 * - `faces.bin`: faces of the servants instead of those in the app, for new servants
 * - `story/war_*.json`: battles of new chapters, or other ones instead of the file with the same name in the app
 */
@Singleton
class AndroidAiFiles @Inject constructor(@param:ApplicationContext private val context: Context) :
    AiFiles,
    DeckFiles {
    private val folder get() = File(context.getExternalFilesDir(null), "fgagent").apply { mkdirs() }
    private val setupFile get() = File(folder, "battle.json")

    /** Not for the user */
    private val lastPartyFile get() = File(context.filesDir, "last_party.json")
    private val storyFolder get() = File(folder, "story").apply { mkdirs() }
    private val userModel get() = userModel(AiModel.Battle)
    private fun userModel(model: AiModel) = File(folder, model.file).takeIf { it.isFile }

    override val tables by lazy {
        ServantTables.parse(context.assets.open(TABLES).use { it.readBytes().decodeToString() })
    }

    override val faces by lazy {
        val added = File(folder, "faces.bin").takeIf { it.isFile }
        try {
            FaceBook(added?.readBytes() ?: context.assets.open(FACES).use { it.readBytes() })
        } catch (e: IllegalArgumentException) {
            throw BattleSetupException(context.getString(R.string.ai_battle_bad_faces, added?.name ?: FACES), e)
        }
    }

    override val modelName
        get() = userModel?.name ?: OnnxBattlePolicy.BUNDLED_MODEL.substringAfterLast('/')

    override val questLetters by lazy { QuestLetters(asset(LETTERS)) }

    override val deckBook by lazy { DeckBook.parse(asset("decks/decks.json").decodeToString()) }

    override val deckStories by lazy { DeckStories.parse(asset("decks/story.json").decodeToString()) }

    override val growthCosts by lazy { GrowthCosts.parse(asset("account/costs.json").decodeToString()) }

    override fun openDeckNet() = DeckNet(userModel(AiModel.Parties)?.readBytes() ?: asset(DECK_MODEL))

    override fun openGrowthNet() = GrowthNet(asset(GROWTH_MODEL))

    private fun asset(path: String) = context.assets.open(path).use { it.readBytes() }

    /** Whether the user has replaced this one */
    fun hasOwn(model: AiModel) = userModel(model) != null

    /**
     * @return what kind of model this is
     * @throws BattleSetupException if it is none of them. The one from before stays then.
     */
    fun useModel(open: () -> InputStream): AiModel {
        val new = File(folder, "model.part")
        try {
            open().use { from -> new.outputStream().use { from.copyTo(it) } }
            val kind = try {
                OnnxBattlePolicy.load(new.path) { context.assets.open(it) }.close()
                AiModel.Battle
            } catch (e: IllegalArgumentException) {
                Timber.d(e, "Not a model for battles")
                DeckNet(new.readBytes()).close()
                AiModel.Parties
            }
            if (!new.renameTo(File(folder, kind.file))) throw IOException("Can't save the model")

            return kind
        } catch (e: Exception) {
            // The runtime has its own exceptions for each way in which a file can be wrong
            throw BattleSetupException(context.getString(R.string.ai_battle_bad_model), e)
        } finally {
            new.delete()
        }
    }

    fun useBundledModel(model: AiModel) {
        userModel(model)?.delete()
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
            val bundled = context.assets.list(STORY).orEmpty()
                .associateWith { name ->
                    { context.assets.open("$STORY/$name").use { it.readBytes().decodeToString() } }
                }
            val added = storyFolder.listFiles { file -> file.extension == "json" }.orEmpty()
                .associate { file -> file.name to { file.readText() } }

            return (bundled + added).toSortedMap().flatMap { (name, read) ->
                try {
                    StoryBattle.parse(read())
                } catch (e: IllegalArgumentException) {
                    throw BattleSetupException(context.getString(R.string.ai_battle_bad_story_file, name), e)
                }
            }
        }

    override fun openPolicy() = OnnxBattlePolicy.load(userModel?.path) { context.assets.open(it) }

    private companion object {
        const val DECK_MODEL = "ai/deck_net.onnx"
        const val GROWTH_MODEL = "ai/trismegistus_mlp_v1.onnx"
        const val TABLES = "ai/fgo_android_tables.json"
        const val STORY = "story"
        const val LETTERS = "quests/letters.bin"
        const val FACES = "faces/faces.bin"
    }
}
