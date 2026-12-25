package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount
import io.github.fate_grand_automata.util.AiModel
import io.github.fate_grand_automata.util.AndroidAccountFiles
import io.github.fate_grand_automata.util.AndroidAiFiles
import io.github.fate_grand_automata.util.RunLog
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import timber.log.Timber
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.coroutines.cancellation.CancellationException

/**
 * Something that a run needs.
 *
 * @param action the button that takes care of it
 */
data class PhoneStep(val key: String, val label: String, val summary: String, val action: String, val isDone: Boolean)

/** What needs a screen of Android. Everything has to be used on the main thread. */
interface Phone {
    val steps: List<PhoneStep>

    /** Whether the button is over the game */
    val isServiceOn: Boolean

    /** Rows for things that Android has to be asked for */
    val settings: List<PhoneSetting>

    fun start()
    fun stop()
    fun doStep(key: String)
    fun doAction(key: String)
}

/**
 * Answers the pages of `harness/ui`, which the app shows like `harness/app.py` does on the PC. The same questions get
 * answers of the same form. In `state`, `phone` has what only the app needs.
 */
@Singleton
class LaplaceApi @Inject constructor(
    private val prefs: PrefsCore,
    private val files: AndroidAiFiles,
    private val accounts: AndroidAccountFiles,
    private val mock: MockBattle,
) {
    private val accountPage by lazy { AccountPage(accounts.catalog) }

    /** @return what the page gets. If something is wrong, that is an `error` for the user. */
    suspend fun answer(path: String, body: JsonObject?, phone: Phone): JsonObject = try {
        withContext(Dispatchers.IO) { answerOrThrow(path, body, phone) }
    } catch (e: CancellationException) {
        throw e
    } catch (e: LaplaceException) {
        Timber.d(e, "No answer to $path")
        error(e.message)
    } catch (e: BattleSetupException) {
        Timber.d(e, "No answer to $path")
        error(e.message)
    } catch (e: Exception) {
        Timber.e(e, "Can't answer $path")
        error("예상하지 못한 문제입니다: ${e.message ?: e.javaClass.simpleName}")
    }

    /**
     * @param path e.g. `face/f_1001.webp` or `item/qp.png`
     * @return `null` if there is no such picture
     */
    fun picture(path: String): ByteArray? {
        val (_, kind, name) = PICTURE.matchEntire(path)?.groupValues ?: return null

        return if (kind == "face") accounts.portrait(name) else accounts.item(name)
    }

    private suspend fun answerOrThrow(path: String, body: JsonObject?, phone: Phone): JsonObject {
        when (path) {
            "state" -> Unit

            "start" -> onMain {
                phone.steps.firstOrNull { !it.isDone }?.let { throw LaplaceException("먼저 ‘${it.label}’부터 해 주세요") }
                phone.start()
            }

            "stop" -> onMain { phone.stop() }

            "step" -> onMain { phone.doStep(body.text("key")) }

            "action" -> return doAction(body.text("key"), phone)

            "account" -> return accountPage.toJson(accounts.account(), files.deckBook::knows)

            // The button over the game reads it, because it needs the screen
            "scan" -> {
                val scan =
                    AccountScan.entries.find { it.name == body.text("scan") }
                        ?: throw LaplaceException("읽을 것을 다시 골라 주세요")
                accounts.ask(scan)
            }

            "settings" -> {
                (body?.get("changes") as? JsonObject)?.let(::change)
                return settings(onMain { phone.settings })
            }

            "mock" -> {
                if (body != null) mock.plan(body.text("quest"))
                return mock.state(onMain { phone.isServiceOn })
            }

            "mock/battles" -> return mock.battles()

            "mock/party" -> {
                mock.ask()
                return mock.state(onMain { phone.isServiceOn })
            }

            else -> throw LaplaceException("앱에는 없는 기능입니다: $path")
        }

        return onMain { state(phone) }
    }

    private suspend fun <T> onMain(block: () -> T) = withContext(Dispatchers.Main) { block() }

    /** With the names of `App.state` in `harness/app.py` */
    private fun state(phone: Phone) = buildJsonObject {
        put("running", false)
        put("mode", "")
        put("last_mode", "")
        putJsonArray("lines") { RunLog.lines.forEach { add(JsonPrimitive(it)) } }
        putJsonObject("phone") {
            put("service", phone.isServiceOn)
            put(
                "reading",
                if (accounts.isReading) {
                    RunLog.lines.lastOrNull { MARK in it }?.substringAfter(MARK)?.trim()
                        ?: ""
                } else {
                    null
                },
            )
            put("asked", accounts.isAsked)
            put("read", accounts.changes)
            putJsonArray("steps") {
                phone.steps.forEach {
                    addJsonObject {
                        put("key", it.key)
                        put("label", it.label)
                        put("summary", it.summary)
                        put("action", it.action)
                        put("done", it.isDone)
                    }
                }
            }
        }
    }

    /** `done` = there is something new to show already */
    private suspend fun doAction(key: String, phone: Phone): JsonObject {
        when (key) {
            BUNDLED_MODEL -> files.useBundledModel(AiModel.Battle)

            BUNDLED_DECK_MODEL -> files.useBundledModel(AiModel.Parties)

            FORGET_ACCOUNT -> accounts.delete()

            else -> {
                onMain { phone.doAction(key) }
                return buildJsonObject { put("done", false) }
            }
        }

        return DONE
    }

    private fun settings(ofPhone: List<PhoneSetting>) = buildJsonObject {
        put("about", "바꾸면 바로 저장되고, 다음 실행부터 적용됩니다")
        putJsonArray("groups") { groups(ofPhone).forEach { add(it.toJson()) } }
        putJsonArray("locked") { LOCKED.forEach { add(JsonPrimitive(it)) } }
    }

    private fun source(model: AiModel) = if (files.hasOwn(model)) "직접 고른 파일을 씁니다" else "앱에 든 모델을 씁니다"

    private fun groups(ofPhone: List<PhoneSetting>) = listOfNotNull(
        SettingGroup(
            "AI 모델",
            "app",
            listOfNotNull(
                ActionSetting(MODEL, "라플라스", "전투를 합니다. ${source(AiModel.Battle)}", "파일 고르기"),
                ActionSetting(BUNDLED_MODEL, "앱에 든 라플라스로 되돌리기", "고른 파일을 지웁니다", "되돌리기").takeIf {
                    files.hasOwn(AiModel.Battle)
                },
                // Which one it is can be seen from the file
                ActionSetting(MODEL, "시바", "파티를 짜고 키울 서번트를 고릅니다. ${source(AiModel.Parties)}", "파일 고르기"),
                ActionSetting(BUNDLED_DECK_MODEL, "앱에 든 시바로 되돌리기", "고른 파일을 지웁니다", "되돌리기").takeIf {
                    files.hasOwn(AiModel.Parties)
                },
            ),
        ),
        SettingGroup("진행", "app", partySettings(prefs)),
        SettingGroup(
            "이 폰",
            "app",
            listOfNotNull(
                ActionSetting(
                    FORGET_ACCOUNT,
                    "읽어 온 계정 지우기",
                    "다른 계정으로 바꿨을 때 씁니다. 게임에는 아무 일도 없습니다",
                    "지우기",
                    confirm = "읽어 온 서번트, 예장, 아이템을 앱에서 지울까요? 다시 보려면 게임에서 새로 읽어야 합니다",
                ).takeIf { accounts.exists },
            ) + ofPhone,
        ).takeIf { it.items.isNotEmpty() },
        SettingGroup("딜레이", "advanced", delaySettings(prefs)),
        SettingGroup(
            "FGA 기능",
            "advanced",
            listOf(
                ActionSetting(FGA_SETTINGS, "FGA 설정", "게임 서버, 화면 인식, 언어, Shizuku 같은 세부 설정", "열기"),
                ActionSetting(FGA_SCRIPTS, "FGA 배틀 스크립트", "AI 대신 정해 둔 순서로 스킬을 쓰는 반복 전투", "열기"),
                ActionSetting(FGA_HELP, "FGA 도움말", "", "열기"),
            ),
        ),
    )

    private fun change(changes: JsonObject) {
        val known = (partySettings(prefs) + delaySettings(prefs)).associateBy { it.key }
        changes.forEach { (key, value) ->
            (known[key] ?: throw LaplaceException("앱에서 바꿀 수 없는 설정입니다: $key")).change(value)
        }
    }

    companion object {
        const val MODEL = "model"
        const val BUNDLED_MODEL = "model_reset"
        const val BUNDLED_DECK_MODEL = "deck_model_reset"
        const val FORGET_ACCOUNT = "forget_account"
        const val FGA_SETTINGS = "fga_settings"
        const val FGA_SCRIPTS = "fga_scripts"
        const val FGA_HELP = "fga_help"

        /** As in `harness/app.py`. `SafetyRules` and the scripts see to it. */
        val LOCKED = listOf("성정석 소비", "과금", "서번트·예장 매각", "성배", "전승결정", "컨티뉴")

        private val DONE = buildJsonObject { put("done", true) }
        private val PICTURE = Regex("""(face|item)/([\w-]+)\.(?:webp|png)""")
        private const val MARK = AiAccount.MARK

        private fun error(text: String?) = buildJsonObject { put("error", text ?: "알 수 없는 문제입니다") }

        private fun JsonObject?.text(name: String) = (this?.get(name) as? JsonPrimitive)?.contentOrNull.orEmpty()
    }
}
