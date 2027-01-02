package io.github.fate_grand_automata.data

import assertk.assertThat
import assertk.assertions.containsExactly
import assertk.assertions.isEqualTo
import org.junit.jupiter.api.io.TempDir
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileNotFoundException
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.test.Test
import kotlin.test.assertFailsWith

class GameDataStoreTest {
    @Test
    fun `only pages of our own releases are ever opened`() {
        assertThat(AppOffer.parse("""{"code": 101, "name": "0.1.1", "size": 5}""").page)
            .isEqualTo("https://github.com/YeeDochi/Laplace/releases/tag/v0.1.1")
        for (name in listOf("../../../other", "0.1", "0.1.1/../x", "")) {
            assertFailsWith<IllegalArgumentException> { AppOffer.parse("""{"code": 101, "name": "$name"}""") }
        }
    }

    @TempDir
    lateinit var phone: File

    private var app = mapOf(
        "game_data.json" to """{"schema": ${GameDataStore.SCHEMA}, "version": 2026122701, "content": "x"}""",
        "decks/decks.json" to "decks of the app",
        "story/war_100.json" to "100 of the app",
        "story/war_101.json" to "101 of the app",
    )

    private fun store() = GameDataStore(
        File(phone, "game_data"),
        { path -> app[path]?.byteInputStream() ?: throw FileNotFoundException(path) },
        { folder -> app.keys.filter { it.startsWith("$folder/") }.map { it.removePrefix("$folder/") } },
    )

    private fun GameFiles.text(path: String) = read(path).decodeToString()

    private fun zip(
        version: Int,
        vararg files: Pair<String, String>,
        schema: Int = GameDataStore.SCHEMA,
    ): Pair<File, GameDataOffer> {
        val bytes = ByteArrayOutputStream()
        ZipOutputStream(bytes).use { zip ->
            val stamp = "game_data.json" to """{"schema": $schema, "version": $version}"""
            for ((name, text) in files.toList() + stamp) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(text.toByteArray())
            }
        }
        val file = File(phone, "download.zip").apply { writeBytes(bytes.toByteArray()) }
        val sha = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }

        return file to GameDataOffer(schema, version, "game-data-$version.zip", file.length(), sha)
    }

    private fun GameDataStore.install(download: Pair<File, GameDataOffer>, check: (GameFiles) -> Unit = {}) =
        install(download.first, download.second, check)

    @Test
    fun withoutADownloadTheFilesAreThoseOfTheApp() {
        val store = store()

        assertThat(store.version).isEqualTo(2026122701)
        assertThat(store.text("decks/decks.json")).isEqualTo("decks of the app")
        assertThat(store.names("story")).containsExactly("war_100.json", "war_101.json")
        assertFailsWith<FileNotFoundException> { store.open("story/war_999.json") }
    }

    @Test
    fun aDownloadReplacesTheFilesAndStaysAfterARestart() {
        val store = store()
        store.install(zip(2026122801, "story/war_101.json" to "new", "story/war_102.json" to "102")) {
            // What the check sees is what there will be
            assertThat(it.text("story/war_101.json")).isEqualTo("new")
            assertThat(it.text("story/war_100.json")).isEqualTo("100 of the app")
            assertThat(store.text("story/war_101.json")).isEqualTo("101 of the app")
        }

        for (now in listOf(store, store())) {
            assertThat(now.version).isEqualTo(2026122801)
            assertThat(now.text("story/war_101.json")).isEqualTo("new")
            assertThat(now.text("decks/decks.json")).isEqualTo("decks of the app")
            assertThat(now.names("story")).containsExactly("war_100.json", "war_101.json", "war_102.json")
        }
        // Only the last one counts
        store.install(zip(2026122802, "decks/decks.json" to "newer"))
        assertThat(store.text("decks/decks.json")).isEqualTo("newer")
        assertThat(store.text("story/war_101.json")).isEqualTo("101 of the app")
    }

    /** A servant that is new in Japan must not need a new app. */
    @Test
    fun whatTheJapaneseServerHasComesWithItToo() {
        val files = listOf(
            "servers/Jp/account/catalog.json",
            "servers/Jp/account/pictures/f_5062000.webp",
            "servers/Jp/faces/faces.bin",
            "servers/Jp/quests/letters.bin",
            "Jp/command_codes/250.png",
            "Jp/items/reliquary.png",
        )
        val store = store()
        store.install(zip(2026122801, *files.map { it to "new" }.toTypedArray()))

        for (file in files) assertThat(store.text(file)).isEqualTo("new")
        // Buttons and digits belong to the code
        for (path in listOf("Jp/ok.png", "Jp/battle_digits/1.png", "servers/Jp/code.so")) {
            assertFailsWith<GameDataException>(path) { store.install(zip(2026122802, path to "bad")) }
        }
    }

    @Test
    fun aNewerAppThrowsTheDownloadAway() {
        store().install(zip(2026122801, "decks/decks.json" to "new"))
        app = app + ("game_data.json" to """{"schema": ${GameDataStore.SCHEMA}, "version": 2026122901}""")

        assertThat(store().text("decks/decks.json")).isEqualTo("decks of the app")
        assertThat(phone.list().orEmpty().toList()).containsExactly("download.zip")
    }

    @Test
    fun whatIsWrongChangesNothing() {
        val store = store()
        store.install(zip(2026122801, "decks/decks.json" to "good"))
        val (file, offer) = zip(2026122802, "decks/decks.json" to "bad")
        val wrong = listOf(
            "another sum" to { store.install(file to offer.copy(sha256 = "0".repeat(64))) },
            "another size" to { store.install(file to offer.copy(size = offer.size + 1)) },
            "another version" to { store.install(file to offer.copy(version = 2026122803)) },
            "a file that the app can't read" to { store.install(file to offer) { error("bad") } },
        )
        for ((name, install) in wrong) assertFailsWith<GameDataException>(name) { install() }
        val others = listOf(
            "../outside.json",
            "decks/../../outside.json",
            "Kr/start_quest.png",
            "lib/code.so",
            "/decks/x.json",
        )
        for (path in others) {
            assertFailsWith<GameDataException>(path) { store.install(zip(2026122802, path to "bad")) }
        }
        assertFailsWith<GameDataException> {
            store.install(zip(2026122802, "decks/decks.json" to "bad", schema = GameDataStore.SCHEMA + 1))
        }

        assertThat(store.text("decks/decks.json")).isEqualTo("good")
        assertThat(store.version).isEqualTo(2026122801)
        assertThat(phone.list().orEmpty().sorted()).containsExactly("download.zip", "game_data")
    }

    @Test
    fun theAppMayEndWhileTheFoldersChange() {
        store().install(zip(2026122801, "decks/decks.json" to "good"))
        File(phone, "game_data").renameTo(File(phone, "game_data.old"))
        File(phone, "game_data.new/decks").mkdirs()

        assertThat(store().text("decks/decks.json")).isEqualTo("good")
        assertThat(phone.list().orEmpty().sorted()).containsExactly("download.zip", "game_data")
    }

    @Test
    fun onlyAnAnswerAboutGameDataCounts() {
        val good = """
            {"schema": 1, "version": 2026122801, "file": "game-data-2026122801.zip", "size": 9, "sha256": "x", "more": 1}
        """

        assertThat(GameDataOffer.parse(good).version).isEqualTo(2026122801)
        for (bad in listOf(
            "<html>",
            "{}",
            good.replace("game-data-2026122801.zip", "../../other/file.zip"),
            good.replace("\"size\": 9", "\"size\": 900000000"),
        )) {
            assertFailsWith<IllegalArgumentException>(bad) { GameDataOffer.parse(bad) }
        }
    }
}
