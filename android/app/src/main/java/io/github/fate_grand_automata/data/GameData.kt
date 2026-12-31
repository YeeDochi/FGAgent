package io.github.fate_grand_automata.data

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.checkModels
import io.github.fate_grand_automata.scripts.fgagent.BattleNames
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.MissionFiles
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.MissionBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStories
import io.github.fate_grand_automata.scripts.fgagent.decks.SideQuests
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import java.io.File
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.properties.ReadOnlyProperty

/**
 * Servants, quests, names, faces and models: everything of the app that follows the game. It comes with the app, and
 * [GameDataUpdates] can put a newer version in its place.
 */
@Singleton
class GameData @Inject constructor(@ApplicationContext context: Context) : GameFiles {
    private val store by lazy {
        GameDataStore(File(context.filesDir, "game_data"), context.assets::open) {
            context.assets.list(it).orEmpty().toList()
        }
    }

    /** Grows with every new version, for everything that was made from the files */
    @Volatile
    var changes = 0
        private set

    val version get() = store.version

    override fun open(path: String) = store.open(path)

    fun names(folder: String) = store.names(folder)

    /** Something that is made from the files when it is needed, and again when there are new ones */
    fun <T : Any> made(make: () -> T) = object : ReadOnlyProperty<Any?, T> {
        private var last: Pair<Int, T>? = null

        @Synchronized
        override fun getValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>): T {
            val now = changes

            return last?.takeIf { it.first == now }?.second ?: make().also { last = now to it }
        }
    }

    fun install(zip: File, offer: GameDataOffer, mayStart: () -> Unit) {
        store.install(zip, offer, ::check, mayStart)
        changes++
    }

    /** Reads all of it once in the way in which it is used. A model that needs other numbers fails here as well. */
    private fun check(files: GameFiles) = with(GameParts(files)) {
        checkModels(tables, open = files::open)
        faces
        catalog
        craftEssenceFaces
        materialFaces
        questLetters
        battleNames
        missions
        deckBook
        deckStories
        sideQuests
        growthCosts
        modelBook
        check(CHAPTERS.any { storyBattles(it).isNotEmpty() })
    }

    private companion object {
        val CHAPTERS = listOf("war_100.json", "war_101.json")
    }
}

/** Where everything is in the files, and how it is read. Each of these is read again each time. */
class GameParts(private val files: GameFiles) {
    private fun text(path: String) = files.read(path).decodeToString()

    val tables get() = ServantTables.parse(text("ai/fgo_android_tables.json"))
    val faces get() = FaceBook(files.read(FACES))
    val catalog get() = Catalog.parse(text("account/catalog.json"), text("account/command_codes.json"))
    val craftEssenceFaces get() = FaceBook(files.read("faces/ces.bin"))
    val materialFaces get() = FaceBook(files.read("faces/materials.bin"))
    val questLetters get() = QuestLetters(files.read("quests/letters.bin"))
    val battleNames
        get() = BattleNames(text("account/battle_names.json"), QuestLetters(files.read("faces/name_letters.bin")))
    val missions
        get() = MissionFiles(
            MissionBook(text("quests/missions.json")),
            QuestLetters(files.read("quests/mission_letters.bin")),
            QuestAtlas(text("quests/free_quests.json")),
        )
    val deckBook get() = DeckBook.parse(text("decks/decks.json"))
    val deckStories get() = DeckStories.parse(text("decks/story.json"))
    val sideQuests get() = SideQuests.parse(text("decks/quests.json"))
    val growthCosts get() = GrowthCosts.parse(text("account/costs.json"))

    val modelBook get() = ModelBook.parse(text("ai/models.json"))

    /** @param file one of those in [STORY] */
    fun storyBattles(file: String) = StoryBattle.parse(text("$STORY/$file"))

    companion object {
        const val STORY = "story"
        const val FACES = "faces/faces.bin"
    }
}
