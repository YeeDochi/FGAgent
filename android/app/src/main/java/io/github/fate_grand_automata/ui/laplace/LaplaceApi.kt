package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.data.GameDataOffer
import io.github.fate_grand_automata.data.GameDataUpdates
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.runner.OverlayButton
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.fgagent.account.offers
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
import java.io.IOException
import java.util.UUID
import javax.inject.Inject
import javax.inject.Provider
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

    /** Opens the editor of FGA. @param id of a new one if there is no such script */
    fun openScript(id: String)
}

/**
 * Answers the pages in `assets/laplace`.
 */
@Singleton
class LaplaceApi @Inject constructor(
    private val prefs: PrefsCore,
    private val files: AndroidAiFiles,
    private val accounts: AndroidAccountFiles,
    private val mock: MockBattle,
    private val button: OverlayButton,
    private val data: GameData,
    private val updates: GameDataUpdates,
    val fga: Provider<FgaScripts>,
) {
    private val accountPage by data.made(accounts::isJapanese) { AccountPage(accounts.catalog, accounts.values) }

    /** For what the first page needs, while the browser is still starting */
    suspend fun warmUp() {
        withContext(Dispatchers.IO) { accountPage }
    }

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

        return when (kind) {
            "face" -> accounts.portrait(name)
            "item" -> accounts.item(name)
            "material" -> fga.get().material(name)
            else -> accounts.look(name)
        }
    }

    private suspend fun answerOrThrow(path: String, body: JsonObject?, phone: Phone): JsonObject {
        when (path) {
            "state" -> updates.look()

            // Only the button of the page asks for it
            "data" -> updates.download()

            "start" -> onMain {
                phone.steps.firstOrNull { !it.isDone }?.let { throw LaplaceException("먼저 ‘${it.label}’부터 해 주세요") }
                phone.start()
            }

            "stop" -> onMain { phone.stop() }

            "step" -> onMain { phone.doStep(body.text("key")) }

            "action" -> return doAction(body.text("key"), phone)

            "account" -> return accountPage.toJson(accounts.account(), accounts.tellsUnreadable())

            "accounts" -> return accountList()

            "accounts/choose" -> return switch { accounts.choose(id(body)) }

            "accounts/add" -> return switch { accounts.add(body.text("name")) }

            "accounts/rename" -> {
                accounts.rename(id(body), body.text("name"))
                return accountList()
            }

            "accounts/delete" -> return switch { accounts.delete(id(body)) }

            "accounts/progress" -> return switch { accounts.forgetProgress(id(body)) }

            // To choose one for a card that the scan could not read
            "cards" -> return accountPage.everyCard(part(body))

            "card" -> answerCard(body ?: throw LaplaceException("카드를 다시 골라 주세요"))

            // The user says that a servant is different from what was read
            "servant" -> correct(body ?: throw LaplaceException("서번트를 다시 골라 주세요"))

            // The button over the game reads it, because it needs the screen
            "scan" -> {
                val scan =
                    AccountScan.entries.find { it.name == body.text("scan") && accounts.values.offers(it) }
                        ?: throw LaplaceException("읽을 것을 다시 골라 주세요")
                accounts.ask(scan)
            }

            "settings" -> {
                (body?.get("changes") as? JsonObject)?.let(::change)
                return settings(onMain { phone.settings })
            }

            "fga" -> return fga.get().toJson(isBrief = body != null)

            "fga/seen" -> {
                fga.get().import.forgetResult()
                return DONE
            }

            "fga/open" -> {
                val id = body.text("id")
                if (!fga.get().has(id)) throw LaplaceException("이미 지운 스크립트입니다")
                fga.get().onOpen(id)
                onMain { phone.openScript(id) }
                return DONE
            }

            "fga/new" -> {
                val id = UUID.randomUUID().toString()
                fga.get().onOpen(id)
                onMain { phone.openScript(id) }
                return DONE
            }

            "mock" -> {
                if (body != null) mock.plan(body.text("quest"))
                return mock.state(onMain { phone.isServiceOn })
            }

            "mock/battles" -> return mock.battles()

            // Apart from the account, which would have to wait for the book
            "mock/unknown" -> return buildJsonObject {
                val servants = accounts.account().servants.map { it.number }
                putNumbers("servants", servants.filterNot(files.deckBook::knows))
            }

            "mock/party" -> {
                mock.ask()
                return mock.state(onMain { phone.isServiceOn })
            }

            else -> throw LaplaceException("앱에는 없는 기능입니다: $path")
        }

        return onMain { state(phone) }
    }

    private fun id(body: JsonObject?) =
        body.text("id").toIntOrNull()?.takeIf { id -> accounts.entries.any { it.id == id } }
            ?: throw LaplaceException("이미 지운 계정입니다")

    /** @param change says whether it could be done */
    private fun switch(change: () -> Boolean): JsonObject {
        try {
            if (!change()) throw LaplaceException("라플라스가 게임에서 하는 일이 끝난 뒤에 해 주세요")
        } catch (e: IOException) {
            throw LaplaceException("계정을 저장하지 못했습니다. 폰의 저장 공간을 확인하세요", e)
        }
        return accountList()
    }

    private fun accountList() = buildJsonObject {
        put("chosen", accounts.chosen.id)
        putJsonArray("accounts") {
            accounts.entries.forEach {
                addJsonObject {
                    put("id", it.id)
                    put("name", it.name)
                    put("servants", it.servants)
                    put("read", it.readAt)
                    put("unreadable", it.isUnreadable)
                }
            }
        }
    }

    private fun part(body: JsonObject?) = PARTS[body.text("part")] ?: throw LaplaceException("카드를 다시 골라 주세요")

    private fun answerCard(body: JsonObject) {
        // It would be lost when the scan saves what it has read
        if (accounts.isReading) throw LaplaceException("계정을 다 읽은 뒤에 해 주세요")
        val answer = CardAnswer(accounts.catalog, body, accounts.values)
        if (!accounts.answer(part(body), body.text("guess").toIntOrNull() ?: 0, answer::about)) {
            throw LaplaceException("이미 정리된 카드입니다")
        }
    }

    private fun correct(body: JsonObject) {
        if (!accounts.correct(CardAnswer(accounts.catalog, body, accounts.values)::correct)) {
            throw LaplaceException("라플라스가 게임에서 하는 일이 끝난 뒤에 해 주세요")
        }
    }

    private suspend fun <T> onMain(block: () -> T) = withContext(Dispatchers.Main) { block() }

    /** `app.js` knows the names. */
    private fun state(phone: Phone) = buildJsonObject {
        put("running", false)
        put("mode", "")
        put("last_mode", "")
        putJsonArray("lines") { RunLog.lines.forEach { add(JsonPrimitive(it)) } }
        putJsonObject("phone") {
            put("service", phone.isServiceOn)
            put(
                "reading",
                if (accounts.isReading) button.scan?.text().orEmpty() else null,
            )
            put("asked", accounts.isAsked)
            put("copies", accounts.values.offers(AccountScan.Copies))
            put("account", accounts.chosen.name)
            put("data", news())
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

    /** Where the newer app is. `null` = there is none */
    val appPage get() = updates.app?.page

    /** What there is to say about newer game data, and about a newer app */
    private fun news() = buildJsonObject {
        put("version", data.version)
        put("app", updates.app?.name)
        fun offer(state: String, offer: GameDataOffer) {
            put("state", state)
            put("summary", offer.summary)
            put("size", offer.size)
        }
        when (val now = updates.state) {
            GameDataUpdates.State.Current, is GameDataUpdates.State.Done -> put("state", "current")

            GameDataUpdates.State.NeedsApp -> put("state", "needsApp")

            is GameDataUpdates.State.Offered -> {
                offer("offered", now.offer)
                put("problem", now.problem?.name)
            }

            is GameDataUpdates.State.Loading -> {
                offer("loading", now.offer)
                put("percent", now.percent)
            }

            is GameDataUpdates.State.Waiting -> offer("waiting", now.offer)
        }
    }

    /** `done` = there is something new to show already, and `say` = what to tell the user */
    private suspend fun doAction(key: String, phone: Phone): JsonObject {
        when (key) {
            in DELETE_MODEL -> files.deleteOwn(DELETE_MODEL.getValue(key))

            CHECK_DATA -> {
                try {
                    updates.check(isAsked = true)
                } catch (e: IOException) {
                    throw LaplaceException("확인하지 못했습니다. 인터넷 연결을 확인하세요", e)
                }
                return buildJsonObject {
                    put("done", true)
                    put(
                        "say",
                        updates.app?.let { "새 버전의 앱이 나왔습니다 (${it.name}). ‘내 계정’에서 볼 수 있습니다" } ?: when (updates.state) {
                            is GameDataUpdates.State.Offered -> "새 게임 데이터가 있습니다. ‘내 계정’에서 받을 수 있습니다"
                            GameDataUpdates.State.NeedsApp -> "새 게임 데이터는 새 버전의 앱이 있어야 쓸 수 있습니다"
                            is GameDataUpdates.State.Loading, is GameDataUpdates.State.Waiting -> "새 게임 데이터를 받는 중입니다"
                            else -> "지금 데이터가 가장 새것입니다"
                        },
                    )
                }
            }

            else -> {
                onMain { phone.doAction(key) }
                return buildJsonObject { put("done", false) }
            }
        }

        return DONE
    }

    private fun settings(ofPhone: List<PhoneSetting>) = buildJsonObject {
        putJsonArray("groups") { groups(ofPhone).forEach { add(it.toJson()) } }
        putJsonArray("locked") { LOCKED.forEach { add(JsonPrimitive(it)) } }
    }

    /**
     * It plays from the next run on. In the one that goes on, that is also so for the battles and for another
     * [format][io.github.fate_grand_automata.scripts.ai.ModelFormat]. The rest is opened for each question.
     */
    private fun modelChoice(model: AiModel) = ChoiceSetting(
        "model.${model.name.lowercase()}",
        MODEL_TEXTS.getValue(model).first,
        MODEL_TEXTS.getValue(model).second,
        { files.choices(model).associate { it.key to it.name } },
        { files.chosen(model) },
        prefs.models.getValue(model)::set,
    )

    /** The user can put a file beside those of the app. Which model it is for can be seen from the file. */
    private fun modelSettings() = AiModel.entries.flatMap { model ->
        val name = MODEL_TEXTS.getValue(model).first

        listOfNotNull(
            modelChoice(model),
            ActionSetting(
                DELETE_MODEL.entries.first { it.value == model }.key,
                "$name: 고른 파일 지우기",
                "앱에 든 모델만 남깁니다",
                "지우기",
            ).takeIf { files.hasOwn(model) },
        )
    } + ActionSetting(MODEL, "모델 파일 더하기", "어느 모델인지는 파일을 보고 압니다. 고른 파일을 다음 실행부터 씁니다", "파일 고르기")

    private fun versions() = files.modelVersions.let {
        listOf(
            InfoSetting("version_app", "앱", "", BuildConfig.VERSION_NAME),
            InfoSetting("version_laplace", "라플라스", "전투", it.laplace),
            InfoSetting("version_sheba", "시바", "파티 편성", it.sheba),
            InfoSetting("version_trismegistus", "트리스메기스투스", "키우고 모을 것", it.trismegistus),
            LICENSES,
        )
    }

    private fun groups(ofPhone: List<PhoneSetting>) = listOfNotNull(
        SettingGroup("버전", "app", versions()),
        SettingGroup("AI 모델", "app", modelSettings()),
        SettingGroup(
            "게임 데이터",
            "app",
            listOf(
                ActionSetting(
                    CHECK_DATA,
                    "서번트와 퀘스트 정보",
                    "${versionText(data.version)}. 새 데이터가 나오면 ‘내 계정’과 게임 위의 창에서 알려 줍니다. 버튼을 눌러야만 받습니다",
                    "확인",
                ),
            ),
        ),
        SettingGroup("진행", "app", partySettings(prefs)),
        SettingGroup(
            "이 계정만: ${accounts.chosen.name}",
            "app",
            accountSettings(prefs) + listOfNotNull(
                ActionSetting(
                    EXPORT_ACCOUNT,
                    "계정 내보내기",
                    "읽어 둔 서번트, 예장, 아이템을 파일로 저장합니다. PC의 시뮬레이터에서 쓸 수 있습니다",
                    "저장",
                ).takeIf { accounts.exists },
            ),
        ),
        SettingGroup("화면", "app", lookSettings(prefs)),
        SettingGroup(
            "이 폰",
            "app",
            ofPhone,
        ).takeIf { it.items.isNotEmpty() },
        SettingGroup("딜레이", "advanced", delaySettings(prefs)),
    )

    private fun change(changes: JsonObject) {
        val known = (
            partySettings(
                prefs,
            ) + accountSettings(prefs) + lookSettings(prefs) + delaySettings(prefs) +
                AiModel.entries.map(::modelChoice)
            ).associateBy {
            it.key
        }
        changes.forEach { (key, value) ->
            (known[key] ?: throw LaplaceException("앱에서 바꿀 수 없는 설정입니다: $key")).change(value)
        }
    }

    companion object {
        const val MODEL = "model"

        /** The buttons that delete the file of the user */
        private val DELETE_MODEL = mapOf(
            "model_reset" to AiModel.Battle,
            "deck_model_reset" to AiModel.Parties,
            "growth_model_reset" to AiModel.Growth,
        )

        /** What each of them is called, and what it does */
        private val MODEL_TEXTS = mapOf(
            AiModel.Battle to ("라플라스" to "전투를 합니다"),
            AiModel.Parties to ("시바" to "파티를 짭니다. 트리스메기스투스도 시바에게 승률을 묻습니다"),
            AiModel.Growth to ("트리스메기스투스" to "키우고 모을 것을 고릅니다. v3 시험은 키우기를 켜 두면 소환을 고르지 않습니다"),
        )
        const val CHECK_DATA = "check_data"
        const val EXPORT_ACCOUNT = "export_account"

        /** The page of the newer app, see [appPage] */
        const val APP_PAGE = "app_page"
        const val FGA_IMPORT = "fga_import"
        const val FGA_SETTINGS = "fga_settings"
        const val FGA_SCRIPTS = "fga_scripts"
        const val FGA_HELP = "fga_help"

        /** Their licences want to be in every copy of the app. */
        internal val LICENSES = TextSetting(
            "licenses",
            "라이선스",
            "FGA(Fate/Grand Automata)를 바탕으로 만들었습니다",
            "보기",
            listOf("fga.txt", "fonts.txt"),
        )

        /** `SafetyRules` and the scripts see to it. */
        val LOCKED = listOf("소환이 아닌 곳에 성정석 쓰기", "과금", "서번트·예장 매각", "성배", "전승결정", "성정석·영주 컨티뉴")

        /** 2026122701 is the first one of 27 December 2026 */
        private fun versionText(version: Int) = if (version == 0) {
            "앱에 든 데이터"
        } else {
            "${version / 1_000_000}년 ${version / 10_000 % 100}월 ${version / 100 % 100}일 데이터"
        }

        private val DONE = buildJsonObject { put("done", true) }
        private val PICTURE = Regex("""(face|item|unclear|material)/([\w-]+)\.(?:webp|png|bmp)""")

        private fun error(text: String?) = buildJsonObject { put("error", text ?: "알 수 없는 문제입니다") }

        private fun JsonObject?.text(name: String) = (this?.get(name) as? JsonPrimitive)?.contentOrNull.orEmpty()
    }
}
