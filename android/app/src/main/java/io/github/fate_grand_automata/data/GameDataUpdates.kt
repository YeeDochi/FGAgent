package io.github.fate_grand_automata.data

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.runner.OverlayButton
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import timber.log.Timber
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.time.Duration.Companion.hours
import kotlin.time.Duration.Companion.minutes
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/**
 * Looks on GitHub whether there is newer [GameData], or a newer app. It only says so: nothing is downloaded until the user wants it.
 * This is the only thing for which the app needs the internet, and it tells nothing about the user.
 */
@Singleton
class GameDataUpdates @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val data: GameData,
    private val button: OverlayButton,
) {
    sealed interface State {
        /** Nothing new, as far as the app knows */
        data object Current : State

        /** @param problem why the last try did not work */
        data class Offered(val offer: GameDataOffer, val problem: Problem? = null) : State

        /** There is something new, but only a newer app can read it. */
        data object NeedsApp : State

        data class Loading(val offer: GameDataOffer, val percent: Int) : State

        /** It is here, and goes in when the run is over. */
        data class Waiting(val offer: GameDataOffer) : State

        /** It was just put in. */
        data class Done(val offer: GameDataOffer) : State
    }

    enum class Problem { Internet, Files }

    var state by mutableStateOf<State>(State.Current)
        private set

    /** `null` = this one is the newest, as far as it knows */
    var app by mutableStateOf<AppOffer?>(null)
        private set

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** When to ask again on its own */
    private var next: TimeMark? = null

    private val isRunning get() = button.status != null || button.scan != null

    /** In the background, and not more often than every few hours */
    fun look() {
        scope.launch {
            try {
                check(isAsked = false)
            } catch (e: IOException) {
                Timber.d(e, "Can't look for new game data")
            }
        }
    }

    /**
     * @param isAsked whether the user wants to know it now
     * @throws IOException without internet
     */
    suspend fun check(isAsked: Boolean) = withContext(Dispatchers.IO) {
        synchronized(this@GameDataUpdates) {
            if (state is State.Loading || state is State.Waiting) return@withContext
            if (!isAsked && next?.hasPassedNow() == false) return@withContext
            next = TimeSource.Monotonic.markNow() + AFTER_A_FAILURE
        }
        app = read(APP, AppOffer::parse)?.takeIf { it.code > BuildConfig.VERSION_CODE }
        val found = read(VERSION, GameDataOffer::parse)
        synchronized(this@GameDataUpdates) {
            next = TimeSource.Monotonic.markNow() + AFTER_AN_ANSWER
            if (state is State.Loading || state is State.Waiting) return@withContext
            state = when {
                found == null || found.version <= data.version -> State.Current
                found.schema != GameDataStore.SCHEMA -> State.NeedsApp
                else -> State.Offered(found)
            }
        }
    }

    /** Only when the user has tapped the button for it */
    fun download() {
        val offer = synchronized(this) {
            val offer = (state as? State.Offered)?.offer ?: return
            state = State.Loading(offer, percent = 0)
            offer
        }
        scope.launch {
            val zip = File(context.cacheDir, "game_data.zip")
            state = try {
                fetch(offer, zip)
                data.install(zip, offer) {
                    while (isRunning) {
                        state = State.Waiting(offer)
                        Thread.sleep(LOOK_WAIT_MS)
                    }
                }
                State.Done(offer)
            } catch (e: GameDataException) {
                Timber.w(e, "The game data can't be used")
                State.Offered(offer, Problem.Files)
            } catch (e: IOException) {
                Timber.w(e, "Can't download the game data")
                State.Offered(offer, Problem.Internet)
            } finally {
                zip.delete()
            }
        }
    }

    private fun fetch(offer: GameDataOffer, to: File) {
        val answer = connect(offer.file) ?: throw IOException("${offer.file} is not on GitHub")
        answer.use {
            it.inputStream.use { from ->
                to.outputStream().use { file ->
                    val buffer = ByteArray(1 shl 16)
                    var done = 0L
                    while (true) {
                        val read = from.read(buffer)
                        if (read < 0) break
                        done += read
                        if (done > offer.size) throw GameDataException("it is larger than it should be")
                        file.write(buffer, 0, read)
                        val percent = (done * 100 / offer.size).toInt()
                        if ((state as? State.Loading)?.percent != percent) state = State.Loading(offer, percent)
                    }
                }
            }
        }
    }

    /** @return `null` if there is no such file */
    private fun <T> read(file: String, parse: (String) -> T): T? = connect(file)?.use { answer ->
        try {
            parse(answer.inputStream.use { it.readBytes() }.decodeToString())
        } catch (e: IllegalArgumentException) {
            throw IOException("$file on GitHub can't be read", e)
        }
    }

    /** @return `null` if there is no such file */
    private fun connect(file: String): HttpURLConnection? {
        val connection = URL(BuildConfig.GAME_DATA_URL + file).openConnection() as HttpURLConnection
        connection.connectTimeout = TIMEOUT_MS
        connection.readTimeout = TIMEOUT_MS
        // Without this, Android would tell which phone it is
        connection.setRequestProperty("User-Agent", "Laplace")
        try {
            return when (val code = connection.responseCode) {
                HttpURLConnection.HTTP_OK -> connection

                HttpURLConnection.HTTP_NOT_FOUND -> {
                    connection.disconnect()
                    null
                }

                else -> throw IOException("GitHub answers $code")
            }
        } catch (e: IOException) {
            connection.disconnect()
            throw e
        }
    }

    private inline fun <T> HttpURLConnection.use(act: (HttpURLConnection) -> T) = try {
        act(this)
    } finally {
        disconnect()
    }

    private companion object {
        const val VERSION = "version.json"
        const val APP = "app.json"
        const val TIMEOUT_MS = 20_000
        const val LOOK_WAIT_MS = 2_000L
        val AFTER_AN_ANSWER = 6.hours
        val AFTER_A_FAILURE = 10.minutes
    }
}
