package io.github.fate_grand_automata.runner

import android.Manifest.permission.POST_NOTIFICATIONS
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import dagger.hilt.android.scopes.ServiceScoped
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.ui.main.MainActivity
import io.github.fate_grand_automata.util.RunLog
import timber.log.Timber
import javax.inject.Inject

/** @param notification makes the channel for messages, which is used here too */
@ServiceScoped
class LaplaceTalk @Inject constructor(
    private val service: Service,
    @Suppress("unused") private val notification: ScriptRunnerNotification,
) : RunTalk {
    override fun say(text: String) {
        RunLog.add(text)
        // Info level, so that a finished battle can be followed in the log of any build
        Timber.i("FGAgent: $text")
    }

    /** The notification stays until the user taps it, which opens the account in the app. */
    override fun unclearCards(count: Int) {
        // Android 13+ needs a notification permission
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(service, POST_NOTIFICATIONS) != PERMISSION_GRANTED
        ) {
            return
        }

        val account = Intent(service, MainActivity::class.java)
            .addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP,
            )
            .putExtra(MainActivity.SHOWS_ACCOUNT, true)
        val text = service.getString(R.string.account_unclear, count)

        NotificationManagerCompat.from(service).notify(
            UNCLEAR_CARDS,
            NotificationCompat.Builder(service, CHANNEL)
                .setContentTitle(service.getString(R.string.account_unclear_title))
                .setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setSmallIcon(R.mipmap.notification_icon)
                .setContentIntent(
                    PendingIntent.getActivity(
                        service,
                        UNCLEAR_CARDS,
                        account,
                        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                    ),
                )
                .setAutoCancel(true)
                .setOnlyAlertOnce(true)
                .build(),
        )
    }

    companion object {
        /** FGA's own for messages */
        private const val CHANNEL = "message"

        /** The number of the notification. FGA has 1 and 2. */
        const val UNCLEAR_CARDS = 3
    }
}
