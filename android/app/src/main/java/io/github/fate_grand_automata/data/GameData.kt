package io.github.fate_grand_automata.data

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.checkModels
import io.github.fate_grand_automata.scripts.enums.GameServer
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
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import kotlinx.serialization.json.Json
import java.io.File
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.properties.ReadOnlyProperty

/**
 * Servants, quests, names, faces and models: everything of the app that follows the game. It comes with the app, and
 * [GameDataUpdates] can put a newer version in its place.
 */
@Singleton
class GameData @Inject constructor(@ApplicationContext context: Context, private val prefs: IPreferences) : GameFiles {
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

    /** The parts that belong to the server on which the game is played now */
    val parts get() = GameParts(this, isJapanese)
    val server get() = prefs.gameServer
    val isJapanese get() = server is GameServer.Jp

    override fun open(path: String) = store.open(path)

    fun names(folder: String) = store.names(folder)

    /**
     * Something that is made from the files when it is needed, and again when there are new ones or another server
     *
     * @param server whether it is the Japanese one, if that is not for the game that is played now
     */
    fun <T : Any> made(server: () -> Boolean = ::isJapanese, make: () -> T) = object : ReadOnlyProperty<Any?, T> {
        private var last: Pair<Pair<Int, Boolean>, T>? = null

        @Synchronized
        override fun getValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>): T {
            val now = changes to server()

            return last?.takeIf { it.first == now }?.second ?: make().also { last = now to it }
        }
    }

    fun install(zip: File, offer: GameDataOffer, mayStart: () -> Unit) {
        store.install(zip, offer, ::check, mayStart)
        changes++
    }

    /** Reads all of it once in the way in which it is used. A model that needs other numbers fails here as well. */
    private fun check(files: GameFiles) {
        checkModels(GameParts(files).tables, open = files::open)
        // Those for Japan are added to the Korean ones, so both have to fit together
        for (isJapanese in listOf(false, true)) check(GameParts(files, isJapanese))
    }

    private fun check(parts: GameParts) = with(parts) {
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

/**
 * Where everything is in the files, and how it is read. Each of these is read again each time.
 *
 * @param isJapanese whether the game is the Japanese one. It has more cards than the Korean one, and the words on its screens are
 * others. `python -m harness.japan` in FGAgent makes the files for it.
 */
class GameParts(private val files: GameFiles, private val isJapanese: Boolean = false) {
    private fun text(path: String) = files.read(path).decodeToString()

    /** Where a file is that Japan has instead of the Korean one */
    private fun own(path: String) = if (isJapanese) "$JAPAN/$path" else path

    private fun catalog(folder: String) =
        Catalog.parse(text("${folder}account/catalog.json"), text("${folder}account/command_codes.json"))

    private val japaneseCatalog get() = catalog("$JAPAN/")
    private val questNames
        get() = if (isJapanese) {
            Json.decodeFromString<Map<Int, String>>(
                text("$JAPAN/quests/names.json"),
            )
        } else {
            emptyMap()
        }

    val tables get() = ServantTables.parse(text("ai/fgo_android_tables.json"))
    val faces get() = FaceBook(files.read(FACES)).let {
        if (isJapanese) it.plus(FaceBook(files.read("$JAPAN/$FACES"))) else it
    }
    val catalog get() = catalog("").let { if (isJapanese) it + japaneseCatalog else it }
    val craftEssenceFaces: FaceBook
        get() {
            val korean = FaceBook(files.read(ESSENCES))
            if (!isJapanese) return korean
            // Each file counts the places in its own catalog. Korea can have got some of them since
            val added = japaneseCatalog.craftEssences.keys.toList()
            val known = catalog("").craftEssences.keys
            val all = catalog

            return korean.plus(FaceBook(files.read("$JAPAN/$ESSENCES"))) { place ->
                added[place - 1].takeIf { it !in known }?.let(all::placeOf)
            }
        }
    val materialFaces get() = FaceBook(files.read("faces/materials.bin"))
    val questLetters get() = QuestLetters(files.read(own("quests/letters.bin")))
    val battleNames
        get() = BattleNames(
            text(own("account/battle_names.json")),
            QuestLetters(files.read(own("faces/name_letters.bin"))),
        )

    /** The weekly missions, and the quests that have something for them */
    val missions
        get() = MissionFiles(
            MissionBook(text(own("quests/missions.json"))),
            QuestLetters(files.read(own("quests/mission_letters.bin"))),
            QuestAtlas(text(own("quests/free_quests.json"))),
        )
    val deckBook get() = DeckBook.parse(text("decks/decks.json"))
    val deckStories get() = DeckStories.parse(text("decks/story.json"))
    val sideQuests get() = SideQuests.parse(text("decks/quests.json")).named(questNames)
    val growthCosts
        get() = GrowthCosts.parse(text("account/costs.json")).let {
            if (isJapanese) it + GrowthCosts.parse(text("$JAPAN/account/costs.json")) else it
        }

    val modelBook get() = ModelBook.parse(text("ai/models.json"))

    /** @param file one of those in [STORY] */
    fun storyBattles(file: String) = StoryBattle.parse(text("$STORY/$file"), questNames)

    companion object {
        const val STORY = "story"
        const val FACES = "faces/faces.bin"
        private const val ESSENCES = "faces/ces.bin"
        const val JAPAN = "servers/Jp"
    }
}
