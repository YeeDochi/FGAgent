package io.github.fate_grand_automata.ui.laplace

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.colorResource
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import io.github.fate_grand_automata.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import timber.log.Timber
import java.io.IOException

/** For telling the pages something. Everything has to be used on the main thread. */
class LaplacePage {
    internal var web: WebView? = null

    /** What the system covers of the top, right, bottom and left edge, in dp. The pages are read on another thread. */
    @Volatile
    internal var edges = listOf(0f, 0f, 0f, 0f)

    /** The state has changed. */
    fun refresh() = run("laplaceRefresh?.()")

    /** Shows [text] for a moment, and everything else anew. */
    fun tell(text: String) = run("laplaceTells?.(${JsonPrimitive(text)})")

    /** Whether the pages can be told something. After a new start they first have to load. */
    private var isReady = false
    private var wantsAccount = false

    /** Opens the tab with the account anew, or as soon as the pages are there. */
    fun showAccount() {
        if (isReady) run("laplaceShows?.('account')") else wantsAccount = true
    }

    internal fun onLoading() {
        isReady = false
    }

    /** The pages have asked for something, so all of their code is there. */
    internal fun onAsked() {
        if (isReady) return
        isReady = true
        if (wantsAccount) showAccount()
        wantsAccount = false
    }

    internal fun moveEdges(to: List<Float>) {
        edges = to
        run("laplaceEdges?.(${to.joinToString()})")
    }

    /** @param onDone `false` if there was nothing to go back from */
    internal fun goBack(onDone: (Boolean) -> Unit) {
        val web = web ?: return onDone(false)
        web.evaluateJavascript("window.laplaceBack?.() ?? false") { onDone(it == "true") }
    }

    /** `window.` lets a function be missing that the pages don't have yet while they load */
    private fun run(script: String) {
        web?.evaluateJavascript("window.$script", null)
    }
}

/**
 * The pages in `assets/laplace`. Nothing is loaded from anywhere else, and what the pages ask for is
 * answered by [LaplaceApi].
 *
 * @param onLeave the user goes back from the first page
 */
@Composable
fun LaplaceWeb(page: LaplacePage, phone: Phone, api: LaplaceApi, onLeave: () -> Unit) {
    val scope = rememberCoroutineScope()
    val currentPhone by rememberUpdatedState(phone)
    val background = colorResource(R.color.laplace_ground)

    // The activity is made anew when the phone is turned
    var tab by rememberSaveable { mutableStateOf("account") }

    // The system can end the process that draws the pages
    var restarts by remember { mutableIntStateOf(0) }

    val edges = systemEdges()
    LaunchedEffect(edges) { page.moveEdges(edges) }

    BackHandler {
        page.goBack { wentBack -> if (!wentBack) onLeave() }
    }

    key(restarts) {
        // At night the browser paints its own black until it has the page
        var isPainted by remember { mutableStateOf(false) }

        Box {
            AndroidView(
                factory = { context ->
                    page.edges = edges
                    webView(
                        context,
                        client = PagesClient(
                            context,
                            api,
                            page,
                            onTab = { tab = it },
                            onPainted = { isPainted = true },
                            onGone = { restarts++ },
                        ),
                        bridge = Bridge(page, scope) { path, body -> api.answer(path, body, currentPhone) },
                    ).also {
                        page.web = it
                        page.onLoading()
                        it.loadUrl("$HOME#$tab")
                    }
                },
                update = { it.setBackgroundColor(background.toArgb()) },
                onRelease = {
                    if (page.web == it) page.web = null
                    it.destroy()
                },
                modifier = Modifier
                    .fillMaxSize()
                    .imePadding(),
            )
            if (!isPainted) Box(Modifier.fillMaxSize().background(background))
        }
    }
}

@Composable
private fun systemEdges(): List<Float> {
    val density = LocalDensity.current
    val direction = LocalLayoutDirection.current
    val covered = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    // The keyboard already takes its own place away from the page
    val bottom = covered.getBottom(density) - WindowInsets.ime.getBottom(density)

    return listOf(
        covered.getTop(density),
        covered.getRight(density, direction),
        bottom.coerceAtLeast(0),
        covered.getLeft(density, direction),
    ).map { it / density.density }
}

@SuppressLint("SetJavaScriptEnabled")
private fun webView(context: Context, client: WebViewClient, bridge: Bridge) = WebView(context).apply {
    // Without a fixed height, `vh` and `dvh` are 0 in the pages
    layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
    settings.javaScriptEnabled = true
    settings.allowFileAccess = false
    settings.allowContentAccess = false
    settings.blockNetworkLoads = true
    webViewClient = client
    addJavascriptInterface(bridge, "Laplace")
    // `systemEdges` says it, as not every version knows what to do with these
    ViewCompat.setOnApplyWindowInsetsListener(this) { _, _ -> WindowInsetsCompat.CONSUMED }
}

/** Loads the browser while Android still draws the first frame of the app, which takes about as long. Not for the main thread. */
fun warmUpWeb(context: Context) {
    try {
        // Only because it has to load the browser for this
        WebSettings.getDefaultUserAgent(context)
    } catch (e: Exception) {
        // Then the page says it, when it is made
        Timber.w(e, "The browser can't be loaded")
    }
}

/** `window.Laplace` in the pages. The answer goes to `laplaceAnswers`. */
private class Bridge(
    private val page: LaplacePage,
    private val scope: CoroutineScope,
    private val answer: suspend (path: String, body: JsonObject?) -> JsonObject,
) {
    /** @param body JSON, or `null` for asking only */
    @JavascriptInterface
    fun call(id: Int, path: String, body: String?) {
        scope.launch {
            page.onAsked()
            val answer = answer(path, body?.let { Json.parseToJsonElement(it) as? JsonObject })
            page.web?.evaluateJavascript("laplaceAnswers($id, $answer)", null)
        }
    }
}

/** Serves the pages from the assets, and lets them go nowhere else. */
private class PagesClient(
    private val context: Context,
    private val api: LaplaceApi,
    private val page: LaplacePage,
    private val onTab: (String) -> Unit,
    private val onPainted: () -> Unit,
    private val onGone: () -> Unit,
) : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
        val path = request.url.path.orEmpty().removePrefix("/").ifEmpty { "index.html" }
        val content = (if (request.url.host == HOST && request.method == "GET") read(path) else null)
            ?: return WebResourceResponse("text/plain", "utf-8", 404, "Not Found", emptyMap(), "".byteInputStream())
        // Pictures never change
        val headers = mapOf(
            "Content-Security-Policy" to POLICY,
            "Cache-Control" to if (path.startsWith(API)) "private, max-age=604800" else "no-cache",
        )

        return WebResourceResponse(typeOf(path), "utf-8", 200, "OK", headers, content.inputStream())
    }

    private fun read(path: String): ByteArray? = when {
        path.startsWith(API) -> api.picture(path.removePrefix(API))

        path == "index.html" -> {
            // From the start, so that nothing jumps
            val edges = page.edges.zip(listOf("top", "right", "bottom", "left")) { size, side ->
                "--edge-$side: ${size}px"
            }
            asset(path)?.decodeToString()
                ?.replaceFirst("<html ", "<html style=\"${edges.joinToString("; ")}\" ")
                ?.encodeToByteArray()
        }

        else -> asset(path)
    }

    private fun asset(path: String) = try {
        context.assets.open("$FOLDER/$path").use { it.readBytes() }
    } catch (e: IOException) {
        Timber.d(e, "The pages have no $path")
        null
    }

    private fun typeOf(path: String) = when (path.substringAfterLast('.')) {
        "html" -> "text/html"
        "css" -> "text/css"
        "js" -> "text/javascript"
        "txt" -> "text/plain"
        "png" -> "image/png"
        "webp" -> "image/webp"
        "bmp" -> "image/bmp"
        "svg" -> "image/svg+xml"
        "ttf" -> "font/ttf"
        else -> "application/octet-stream"
    }

    override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) {
        Uri.parse(url).fragment?.let(onTab)
    }

    override fun onPageCommitVisible(view: WebView, url: String) = onPainted()

    override fun onPageFinished(view: WebView, url: String) {
        // They often become known while the page loads, when it can't be told yet
        page.moveEdges(page.edges)
    }

    override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
        Timber.w("The process of the pages is gone. Crashed: ${detail.didCrash()}")
        onGone()
        return true
    }
}

private const val FOLDER = "laplace"
private const val API = "api/"

/** Belongs to Android for pages in assets, so it never leads anywhere */
private const val HOST = "appassets.androidplatform.net"
private const val HOME = "https://$HOST/"
private const val POLICY = "default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'"
