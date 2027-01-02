package io.github.fate_grand_automata.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import timber.log.Timber
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.util.zip.ZipFile

/** Which files of the game are here. @param version the later one is higher */
@Serializable
data class GameDataStamp(val schema: Int, val version: Int)

/** What there is to download, as `python -m harness.game_data pack` says it */
@Serializable
data class GameDataOffer(
    val schema: Int,
    val version: Int,
    val file: String,
    val size: Long,
    val sha256: String,
    val summary: String = "",
) {
    /** So that nothing else than such a file is asked for, whatever the answer is */
    val isValid get() = FILE.matches(file) && size in 1..MAX_ZIP && version > 0

    companion object {
        private val FILE = Regex("""game-data-\d{10}\.zip""")
        private const val MAX_ZIP = 200_000_000L

        /** @throws IllegalArgumentException if it is something else */
        fun parse(json: String) = JSON.decodeFromString<GameDataOffer>(json).also { require(it.isValid) { "$it" } }
    }
}

/**
 * A newer version of the app itself, what `app.json` says. The app only tells of it: the user gets it from its [page].
 *
 * @param code as in the build, so that a higher one is newer
 */
@Serializable
data class AppOffer(val code: Int, val name: String) {
    /** It is made here, so that nothing else is ever opened, whatever the answer is */
    val page get() = "https://github.com/YeeDochi/Laplace/releases/tag/v$name"

    companion object {
        private val NAME = Regex("""\d{1,3}\.\d{1,2}\.\d{1,2}""")

        /** @throws IllegalArgumentException if it is something else */
        fun parse(json: String) =
            JSON.decodeFromString<AppOffer>(json).also { require(NAME.matches(it.name) && it.code > 0) { "$it" } }
    }
}

/** The files that can change without the code: those that come with the app, or newer ones */
fun interface GameFiles {
    /** @throws IOException if there is no such file */
    fun open(path: String): InputStream

    fun read(path: String) = open(path).use { it.readBytes() }
}

/**
 * Keeps a downloaded version of the game data, which is used instead of the files that come with the app. An app that comes
 * with newer ones, or that needs them in another form, throws it away.
 *
 * @param folder where the downloaded files are, and nothing else
 * @param bundled those of the app
 * @param bundledNames what is in a folder of the app
 */
class GameDataStore(
    private val folder: File,
    private val bundled: GameFiles,
    private val bundledNames: (folder: String) -> List<String>,
) : GameFiles {
    private val new = File(folder.path + ".new")
    private val old = File(folder.path + ".old")
    private val own = stamp { bundled.read(STAMP) } ?: GameDataStamp(SCHEMA, 0)

    @Volatile
    private var installed: GameDataStamp? = null

    val version get() = (installed ?: own).version

    init {
        // The app may have ended while the folders changed their places
        if (!folder.exists() && old.exists()) old.renameTo(folder)
        old.deleteRecursively()
        new.deleteRecursively()
        installed =
            stamp { File(folder, STAMP).readBytes() }?.takeIf { it.schema == SCHEMA && it.version > own.version }
        if (installed == null) folder.deleteRecursively()
    }

    private fun stamp(read: () -> ByteArray) = try {
        JSON.decodeFromString<GameDataStamp>(read().decodeToString())
    } catch (e: IOException) {
        Timber.d(e, "No version of the game data")
        null
    } catch (e: IllegalArgumentException) {
        Timber.w(e, "The version of the game data can't be read")
        null
    }

    override fun open(path: String) = File(folder, path).takeIf { installed != null && it.isFile }?.inputStream()
        ?: bundled.open(path)

    /** The names in a folder, without those of other folders in it */
    fun names(path: String): List<String> {
        val added = if (installed == null) emptyList() else File(folder, path).list().orEmpty().toList()

        return (bundledNames(path) + added).distinct().sorted()
    }

    /**
     * @param zip the downloaded file, which stays
     * @param check fails if the app can't use the files that it gets to see
     * @param mayStart waits for the moment when nothing uses the files
     * @throws GameDataException if something is wrong with it. All stays as it was then.
     */
    @Synchronized
    fun install(zip: File, offer: GameDataOffer, check: (GameFiles) -> Unit, mayStart: () -> Unit = {}) {
        try {
            if (zip.length() != offer.size ||
                sha256(zip) != offer.sha256
            ) {
                throw GameDataException("not all of it arrived")
            }
            new.deleteRecursively()
            unpack(zip)
            val stamp = stamp { File(new, STAMP).readBytes() }
            if (stamp?.schema != SCHEMA ||
                stamp.version != offer.version
            ) {
                throw GameDataException("it is another version")
            }
            // As it will be: what is not in it comes with the app
            check { path -> File(new, path).takeIf { it.isFile }?.inputStream() ?: bundled.open(path) }
            mayStart()
            if (folder.exists() && !folder.renameTo(old)) throw IOException("Can't move the last version away")
            if (!new.renameTo(folder)) {
                old.renameTo(folder)
                throw IOException("Can't put the new version in its place")
            }
            installed = stamp
        } catch (e: GameDataException) {
            throw e
        } catch (e: Exception) {
            // Each of the many files has its own way to be wrong
            throw GameDataException("the files can't be used", e)
        } finally {
            new.deleteRecursively()
            old.deleteRecursively()
        }
    }

    private fun unpack(zip: File) = ZipFile(zip).use { archive ->
        var left = MAX_SIZE
        for (entry in archive.entries()) {
            // Such a name can't lead out of the folder either
            if (PATHS.none { it.matches(entry.name) }) throw GameDataException("it has another file: ${entry.name}")
            val file = File(new, entry.name)
            file.parentFile?.mkdirs()
            archive.getInputStream(entry).use { from ->
                file.outputStream().use { to ->
                    val buffer = ByteArray(1 shl 16)
                    while (true) {
                        val read = from.read(buffer)
                        if (read < 0) break
                        left -= read
                        if (left < 0) throw GameDataException("it is too large")
                        to.write(buffer, 0, read)
                    }
                }
            }
        }
    }

    companion object {
        /** Which form the files have. Goes up together with the one in `harness/game_data.py` */
        const val SCHEMA = 4
        private const val STAMP = "game_data.json"
        private const val MAX_SIZE = 400_000_000L

        /** The same as CONTENTS in `harness/game_data.py` */
        private val PATHS = listOf(
            """game_data\.json""",
            """account/\w+\.json""",
            """account/pictures/\w+\.webp""",
            """ai/\w+\.(json|onnx)""",
            """decks/\w+\.json""",
            """faces/\w+\.bin""",
            """quests/\w+\.(json|bin)""",
            """story/war_\d+\.json""",
            """Kr/(banners|ces|command_codes|items|mystic_codes)/[\w+]+\.png""",
            // What the Japanese server has beside that, or instead of it
            """Jp/(banners|command_codes|items)/\w+\.png""",
            """servers/Jp/account/\w+\.json""",
            """servers/Jp/account/pictures/\w+\.webp""",
            """servers/Jp/faces/\w+\.bin""",
            """servers/Jp/quests/\w+\.(json|bin)""",
        ).map(::Regex)

        private fun sha256(file: File): String {
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { from ->
                val buffer = ByteArray(1 shl 16)
                while (true) {
                    val read = from.read(buffer)
                    if (read < 0) break
                    digest.update(buffer, 0, read)
                }
            }

            return digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}

/** What was downloaded can't be used. */
class GameDataException(message: String, cause: Exception? = null) : IOException(message, cause)

private val JSON = Json { ignoreUnknownKeys = true }
