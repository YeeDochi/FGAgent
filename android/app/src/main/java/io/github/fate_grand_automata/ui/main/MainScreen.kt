package io.github.fate_grand_automata.ui.main

import android.Manifest.permission.POST_NOTIFICATIONS
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.result.launch
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.core.net.toUri
import androidx.lifecycle.viewmodel.compose.viewModel
import com.google.accompanist.permissions.ExperimentalPermissionsApi
import com.google.accompanist.permissions.isGranted
import com.google.accompanist.permissions.rememberPermissionState
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.accessibility.TapperService
import io.github.fate_grand_automata.runner.ScriptRunnerService
import io.github.fate_grand_automata.scripts.prefs.wantsMediaProjectionToken
import io.github.fate_grand_automata.shizuku.SHIZUKU_PERMISSION_REQUEST_CODE
import io.github.fate_grand_automata.shizuku.isShizukuReady
import io.github.fate_grand_automata.ui.OnResume
import io.github.fate_grand_automata.ui.StartMediaProjection
import io.github.fate_grand_automata.ui.laplace.ActionSetting
import io.github.fate_grand_automata.ui.laplace.LaplaceApi
import io.github.fate_grand_automata.ui.laplace.LaplacePage
import io.github.fate_grand_automata.ui.laplace.LaplaceWeb
import io.github.fate_grand_automata.ui.laplace.Phone
import io.github.fate_grand_automata.ui.laplace.PhoneStep
import io.github.fate_grand_automata.ui.openLinkIntent
import io.github.fate_grand_automata.ui.prefs.remember
import io.github.fate_grand_automata.util.OpenDocTreePersistable
import rikka.shizuku.Shizuku

/** Screens that the pages of Laplace lead to */
sealed interface MainScreenDestination {
    data object FgaSettings : MainScreenDestination

    data object FgaScripts : MainScreenDestination

    /** The editor. If there is no script with this ID, it is a new one. */
    data class FgaScript(val id: String) : MainScreenDestination
}

/** The app's first screen: the pages of Laplace, with everything that they need from Android. */
@Composable
@OptIn(ExperimentalPermissionsApi::class)
fun MainScreen(vm: MainScreenViewModel = viewModel(), navigate: (MainScreenDestination) -> Unit, onLeave: () -> Unit) {
    val context = LocalContext.current
    val page = remember { LaplacePage() }
    val notifications = rememberPermissionState(permission = POST_NOTIFICATIONS)
    val startMediaProjection = rememberLauncherForActivityResult(StartMediaProjection()) {
        vm.onStartMediaProjectionResult(context, it)
    }
    val pickModel = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) vm.useModel(uri, onDone = page::tell)
    }
    val pickFga = rememberLauncherForActivityResult(OpenDocTreePersistable()) { uri ->
        if (uri != null) vm.laplace.fga.get().import.start(uri, onChange = page::refresh)
    }

    val exportAccount =
        rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
            if (uri != null) vm.exportAccount(uri, onDone = page::tell)
        }

    // Android has no callbacks for most of these, so they are checked again whenever the app comes back
    var access by remember { mutableStateOf(PhoneAccess.read(context)) }
    ShizukuListeners(onChange = { access = PhoneAccess.read(context) })

    val isServiceOn by ScriptRunnerService.serviceStarted
    val isAccessibilityOn by TapperService.serviceStarted
    val useShizuku by vm.prefsCore.useShizuku.remember()

    val phone = object : Phone {
        override val steps = steps(access, useShizuku, isAccessibilityOn)
        override val isServiceOn = isServiceOn

        override val settings = listOfNotNull(
            ActionSetting(
                BATTERY,
                "배터리 제한 풀기",
                "오래 켜 두면 휴대폰이 라플라스를 끌 수 있습니다. 제한을 풀면 계속 돌아갑니다",
                "허용하기",
            ).takeUnless { access.ignoresBattery },
        )

        override fun start() {
            if (ScriptRunnerService.serviceStarted.value) return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !notifications.status.isGranted) {
                notifications.launchPermissionRequest()
            }

            if (vm.prefs.wantsMediaProjectionToken && ScriptRunnerService.mediaProjectionToken == null) {
                startMediaProjection.launch()
            } else {
                ScriptRunnerService.startService(context)
            }
        }

        override fun stop() {
            ScriptRunnerService.stopService(context)
        }

        override fun doStep(key: String) {
            when (key) {
                OVERLAY -> context.open(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, context.packageUri)

                ACCESSIBILITY -> context.open(Settings.ACTION_ACCESSIBILITY_SETTINGS)

                SHIZUKU -> if (access.isShizukuRunning) {
                    Shizuku.requestPermission(SHIZUKU_PERMISSION_REQUEST_CODE)
                } else {
                    page.tell("Shizuku 앱을 열어 먼저 시작해 주세요")
                }
            }
        }

        @SuppressLint("BatteryLife")
        override fun doAction(key: String) {
            when (key) {
                BATTERY -> context.open(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, context.packageUri)

                // There is no type of its own for models
                LaplaceApi.MODEL -> pickModel.launch(arrayOf("*/*"))

                LaplaceApi.APP_PAGE -> vm.laplace.appPage?.let(context::openLinkIntent)

                LaplaceApi.EXPORT_ACCOUNT -> exportAccount.launch("laplace-account.json")

                LaplaceApi.FGA_IMPORT -> pickFga.launch(Uri.EMPTY)

                LaplaceApi.FGA_SETTINGS -> navigate(MainScreenDestination.FgaSettings)

                LaplaceApi.FGA_SCRIPTS -> navigate(MainScreenDestination.FgaScripts)

                // Not the help screen of FGA: its donations and its Discord are not ours
                LaplaceApi.FGA_HELP -> context.openLinkIntent(R.string.link_troubleshoot)
            }
        }

        override fun openScript(id: String) = navigate(MainScreenDestination.FgaScript(id))
    }

    OnResume {
        access = PhoneAccess.read(context)

        val ready = steps(access, useShizuku, TapperService.serviceStarted.value).all { it.isDone }
        if (ready && vm.autoStartService) phone.start()
    }

    LaunchedEffect(phone.steps, isServiceOn) { page.refresh() }

    LaunchedEffect(vm.isAccountAsked) {
        if (vm.isAccountAsked) page.showAccount()
        vm.isAccountAsked = false
    }

    LaplaceWeb(page, phone, vm.laplace, onLeave)
}

/** What the user has allowed, as far as Android doesn't tell about changes. */
private data class PhoneAccess(
    val canDrawOverlays: Boolean,
    val isShizukuRunning: Boolean,
    val isShizukuReady: Boolean,
    val ignoresBattery: Boolean,
) {
    companion object {
        fun read(context: Context) = PhoneAccess(
            canDrawOverlays = Settings.canDrawOverlays(context),
            isShizukuRunning = Shizuku.pingBinder(),
            isShizukuReady = isShizukuReady(),
            ignoresBattery = context.getSystemService(PowerManager::class.java)
                .isIgnoringBatteryOptimizations(context.packageName),
        )
    }
}

private fun steps(access: PhoneAccess, useShizuku: Boolean, isAccessibilityOn: Boolean) = listOf(
    PhoneStep(OVERLAY, "다른 앱 위에 표시", "게임 위에 ▶ 버튼을 띄웁니다", "허용하기", access.canDrawOverlays),
    if (useShizuku) {
        PhoneStep(SHIZUKU, "Shizuku", "게임 화면을 읽고 대신 누릅니다", "허용하기", access.isShizukuReady)
    } else {
        PhoneStep(ACCESSIBILITY, "접근성", "게임 화면을 대신 누릅니다. 목록에서 라플라스를 켜세요", "켜러 가기", isAccessibilityOn)
    },
)

/** Shizuku can be started, stopped or allowed while the app stays open. */
@Composable
private fun ShizukuListeners(onChange: () -> Unit) {
    DisposableEffect(Unit) {
        val onPermission = Shizuku.OnRequestPermissionResultListener { _, _ -> onChange() }
        val onStart = Shizuku.OnBinderReceivedListener(onChange)
        val onEnd = Shizuku.OnBinderDeadListener(onChange)

        Shizuku.addRequestPermissionResultListener(onPermission)
        Shizuku.addBinderReceivedListener(onStart)
        Shizuku.addBinderDeadListener(onEnd)

        onDispose {
            Shizuku.removeRequestPermissionResultListener(onPermission)
            Shizuku.removeBinderReceivedListener(onStart)
            Shizuku.removeBinderDeadListener(onEnd)
        }
    }
}

private val Context.packageUri get() = "package:$packageName".toUri()

/** Not every phone has each of these screens. */
private fun Context.open(settings: String, data: Uri? = null) = try {
    startActivity(Intent(settings, data))
} catch (_: ActivityNotFoundException) {
    startActivity(Intent(Settings.ACTION_SETTINGS))
}

private const val OVERLAY = "overlay"
private const val ACCESSIBILITY = "accessibility"
private const val SHIZUKU = "shizuku"
private const val BATTERY = "battery"
