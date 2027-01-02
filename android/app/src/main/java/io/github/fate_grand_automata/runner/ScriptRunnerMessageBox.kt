package io.github.fate_grand_automata.runner

import android.app.Dialog
import android.app.Service
import android.content.ClipboardManager
import androidx.compose.runtime.Composable
import dagger.hilt.android.scopes.ServiceScoped
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.ui.laplace.WithMotion
import io.github.fate_grand_automata.ui.launcher.MessageSheet
import io.github.fate_grand_automata.ui.launcher.ResultSheet
import io.github.fate_grand_automata.ui.main.MainActivity
import io.github.fate_grand_automata.util.FakedComposeView
import io.github.fate_grand_automata.util.set
import io.github.fate_grand_automata.util.showOverlaySheet
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import javax.inject.Inject
import kotlin.coroutines.resume

@ServiceScoped
class ScriptRunnerMessageBox @Inject constructor(
    private val service: Service,
    private val clipboardManager: ClipboardManager,
    private val notification: ScriptRunnerNotification,
    private val prefsCore: PrefsCore,
) {
    suspend fun show(title: String, message: String, error: Exception? = null) =
        show(about = "$title\n$message", error) { onClose, onCopy -> MessageSheet(title, message, onClose, onCopy) }

    suspend fun show(result: RunResult, error: Exception? = null) = show(result.text, error) { onClose, onCopy ->
        ResultSheet(
            result,
            onClose,
            onCopy,
            onShowAccount = {
                onClose()
                service.startActivity(MainActivity.ofAccount(service))
            },
        )
    }

    /** @param about what is copied along with the [error] */
    private suspend fun show(
        about: String,
        error: Exception?,
        content: @Composable (onClose: () -> Unit, onCopy: (() -> Unit)?) -> Unit,
    ) {
        withContext(Dispatchers.Main) {
            suspendCancellableCoroutine { continuation ->
                var dialog: Dialog? = null
                val sheet = FakedComposeView(service) {
                    WithMotion(prefsCore) {
                        content(
                            { dialog?.dismiss() },
                            error?.let {
                                {
                                    clipboardManager.set(service, it, about)
                                    dialog?.dismiss()
                                }
                            },
                        )
                    }
                }
                dialog = showOverlaySheet(service, sheet.view) {
                    sheet.close()
                    notification.hideMessage()
                    continuation.resume(true)
                }
            }
        }
    }
}
