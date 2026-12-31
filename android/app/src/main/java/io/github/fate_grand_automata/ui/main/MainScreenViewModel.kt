package io.github.fate_grand_automata.ui.main

import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.net.toUri
import androidx.documentfile.provider.DocumentFile
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.runner.ScriptRunnerService
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.ui.laplace.LaplaceApi
import io.github.fate_grand_automata.ui.laplace.warmUpWeb
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.StorageProvider
import io.github.fate_grand_automata.util.SupportImageExtractor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import timber.log.Timber
import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import javax.inject.Inject
import kotlin.coroutines.cancellation.CancellationException

@HiltViewModel
class MainScreenViewModel @Inject constructor(
    val prefsCore: PrefsCore,
    val prefs: IPreferences,
    val storageProvider: StorageProvider,
    val laplace: LaplaceApi,
    private val aiFiles: AndroidAiFiles,
    private val accounts: AndroidAccountFiles,
    @ApplicationContext context: Context,
) : ViewModel() {
    private val resolver = context.contentResolver

    init {
        // For the first page, while Android is still busy with the activity
        viewModelScope.launch(Dispatchers.Default) { warmUpWeb(context) }
        viewModelScope.launch { laplace.warmUp() }

        // init the perServerConfigs
        CoroutineScope(Dispatchers.IO).launch {
            GameServers.values.filterNot {
                it.betterFgo
            }.forEach { server ->
                prefs.addPerServerConfigPref(server)
            }
        }

        // Updates can ship new default support images
        viewModelScope.launch(Dispatchers.IO) {
            if (storageProvider.areSupportImagesOutdated) {
                extractSupportImages(context)
            }
        }
    }

    private suspend fun extractSupportImages(context: Context) {
        try {
            SupportImageExtractor(context, storageProvider).extract()
            Timber.i("Extracted support images after app update")
        } catch (e: Exception) {
            val msg = context.getString(R.string.support_imgs_extract_failed)
            Timber.e(e, msg)

            withContext(Dispatchers.Main) {
                Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
            }
        }
    }

    val autoStartService
        get() =
            prefsCore.autoStartService.get() &&
                oncePerActivityStart.getAndSet(false) &&
                !ScriptRunnerService.serviceStarted.value

    /** Whether the user has tapped a notification about the account */
    var isAccountAsked by mutableStateOf(false)

    private val oncePerActivityStart = AtomicBoolean(false)
    fun activityStarted() = oncePerActivityStart.set(true)

    /** @param onDone gets what to tell the user */
    fun useModel(file: Uri, onDone: (String) -> Unit) {
        viewModelScope.launch {
            val message = try {
                val kind = withContext(Dispatchers.IO) {
                    aiFiles.useModel { resolver.openInputStream(file) ?: throw IOException("Can't open $file") }
                }
                when (kind) {
                    AiModel.Battle -> "다음 실행부터 이 모델로 싸웁니다"
                    AiModel.Parties -> "다음 실행부터 이 모델로 파티를 짭니다"
                    AiModel.Growth -> "다음 실행부터 이 모델로 키울 서번트를 고릅니다"
                }
            } catch (e: BattleSetupException) {
                Timber.w(e, "Not a model")
                e.message.orEmpty()
            }
            onDone(message)
        }
    }

    /** For `python -m harness.app_account` */
    fun exportAccount(file: Uri, onDone: (String) -> Unit) {
        viewModelScope.launch {
            val message = try {
                withContext(Dispatchers.IO) {
                    // Before the file is opened, because that empties it
                    val account = accounts.export()
                        ?: return@withContext "저장된 계정을 읽지 못해 내보내지 않았습니다. ‘내 계정’에서 계정을 다시 읽어 주세요"
                    // Without the t, the end of a longer file would stay
                    val stream = resolver.openOutputStream(file, "wt") ?: throw IOException("Can't open $file")
                    stream.writer().use { it.write(account) }
                    "계정을 파일로 저장했습니다"
                }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                Timber.w(e, "The account can't be exported")
                "파일로 저장하지 못했습니다. 다른 폴더를 골라 다시 해 주세요"
            }
            onDone(message)
        }
    }

    /** Whether a folder is chosen and FGA can still access it. */
    fun hasUsableRootDir(context: Context): Boolean {
        val dirRoot = prefsCore.dirRoot.get()

        return dirRoot.isNotBlank() && DocumentFile.fromTreeUri(context, dirRoot.toUri())?.exists() == true
    }

    // Activity context is needed since we can't show AlertDialog with Application context.
    fun ensureRootDir(context: Context, pickDirectory: () -> Unit): Boolean {
        if (hasUsableRootDir(context)) {
            return true
        }

        val neverChosen = prefsCore.dirRoot.get().isBlank()

        AlertDialog.Builder(context)
            .setTitle(if (neverChosen) R.string.p_choose_folder_title else R.string.p_choose_folder_not_exist_title)
            .setMessage(
                if (neverChosen) R.string.p_choose_folder_message else R.string.p_choose_folder_not_exist_message,
            )
            .setPositiveButton(R.string.p_choose_folder_action) { _, _ ->
                pickDirectory()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()

        return false
    }

    fun onStartMediaProjectionResult(context: Context, intent: Intent?) {
        if (intent == null) {
            Timber.i("MediaProjection cancelled by user")
            ScriptRunnerService.stopService(context)
        } else {
            ScriptRunnerService.startService(context)
            ScriptRunnerService.mediaProjectionToken = intent
        }
    }
}
