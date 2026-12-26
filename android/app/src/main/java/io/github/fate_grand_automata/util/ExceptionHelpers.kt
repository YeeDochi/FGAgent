package io.github.fate_grand_automata.util

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.R
import java.io.PrintWriter
import java.io.StringWriter

val Exception.messageAndStackTrace
    get(): String {
        val sw = StringWriter()
        val pw = PrintWriter(sw)
        printStackTrace(pw)
        return "${message}\n\n$sw"
    }

/**
 * The localized message of a [KnownException], otherwise a generic error with this exception's
 * message.
 */
fun Exception?.displayMessage(context: Context): String = if (this is KnownException) {
    reason.msg(context)
} else {
    "${context.getString(R.string.unexpected_error)}: ${this?.message}"
}

/** @param about what the user has seen of it. With that, the phone and the last lines of the log are copied too. */
fun ClipboardManager.set(context: Context, e: Exception, about: String? = null) {
    val clipData = ClipData.newPlainText(
        context.getString(R.string.unexpected_error),
        listOfNotNull(
            about,
            about?.let { phone(context) },
            about?.let { RunLog.lines.takeLast(LOG_LINES).joinToString("\n") },
            e.messageAndStackTrace,
        ).joinToString("\n\n"),
    )

    setPrimaryClip(clipData)
}

private const val LOG_LINES = 30

/** What decides how the game looks and how fast it is */
private fun phone(context: Context): String {
    val screen = context.resources.displayMetrics
    val cores = Runtime.getRuntime().availableProcessors()

    return "${Build.MODEL}, Android ${Build.VERSION.RELEASE}, ${screen.widthPixels}x${screen.heightPixels} " +
        "(${screen.densityDpi} dpi), $cores cores, ${BuildConfig.VERSION_NAME} ${BuildConfig.BUILD_TYPE}"
}
