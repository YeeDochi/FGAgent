package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.prefs.core.Pref
import io.github.fate_grand_automata.prefs.core.PrefsCore
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlin.math.roundToInt

/** A row of the settings screen, as `settingRow` in `app.js` reads it. */
sealed interface PhoneSetting {
    val key: String

    fun toJson(): JsonObject
}

/** One with a value */
sealed interface ChangeableSetting : PhoneSetting {
    /** @throws LaplaceException if it is out of the limits. Nothing changes then. */
    fun change(value: JsonElement?)
}

/** A whole number, with the words of `harness/app.py` */
class NumberSetting(
    override val key: String,
    private val label: String,
    private val summary: String,
    private val limits: IntRange,
    private val read: () -> Int,
    private val write: (Int) -> Unit,
) : ChangeableSetting {
    override fun toJson() = buildJsonObject {
        put("key", key)
        put("kind", "number")
        put("label", label)
        put("summary", summary)
        put("min", limits.first)
        put("max", limits.last)
        put("value", read())
    }

    override fun change(value: JsonElement?) {
        val new = (value as? JsonPrimitive)?.takeUnless { it.isString }?.intOrNull
        if (new == null || new !in limits) throw LaplaceException("$label: 쓸 수 없는 값입니다")
        write(new)
    }
}

/** On or off, with the words of `harness/app.py` */
class SwitchSetting(
    override val key: String,
    private val label: String,
    private val summary: String,
    private val read: () -> Boolean,
    private val write: (Boolean) -> Unit,
) : ChangeableSetting {
    override fun toJson() = buildJsonObject {
        put("key", key)
        put("kind", "switch")
        put("label", label)
        put("summary", summary)
        put("value", read())
    }

    override fun change(value: JsonElement?) {
        val new = (value as? JsonPrimitive)?.takeUnless { it.isString }?.booleanOrNull
            ?: throw LaplaceException("$label: 쓸 수 없는 값입니다")
        write(new)
    }
}

/** Opens something, or does it at once. @param confirm what the user is asked first */
class ActionSetting(
    override val key: String,
    private val label: String,
    private val summary: String,
    private val button: String,
    private val confirm: String? = null,
) : PhoneSetting {
    override fun toJson() = buildJsonObject {
        put("key", key)
        put("kind", "action")
        put("label", label)
        put("summary", summary)
        put("button", button)
        confirm?.let { put("confirm", it) }
    }
}

/**
 * One of FGA's delays, with the limits of FGA's Fine-tune and the words of `harness/app.py`.
 *
 * @param scale how many of what is stored make one of what is shown
 */
class DelaySetting(
    override val key: String,
    private val label: String,
    private val summary: String,
    private val stored: IntRange,
    private val scale: Int,
    private val unit: String,
    private val usual: Int,
    private val read: () -> Int,
    private val write: (Int) -> Unit,
) : ChangeableSetting {
    constructor(key: String, label: String, summary: String, stored: IntRange, pref: Pref<Int>) :
        this(key, label, summary, stored, scale = 1000, unit = "초", pref.defaultValue, pref::get, pref::set)

    override fun toJson() = buildJsonObject {
        put("key", key)
        put("kind", "decimal")
        put("label", label)
        put("summary", summary)
        put("min", shown(stored.first))
        put("max", shown(stored.last))
        put("step", if (shown(stored.last) <= 2) 0.05 else 0.1)
        put("unit", unit)
        put("default", shown(usual))
        put("value", shown(read()))
    }

    override fun change(value: JsonElement?) {
        val new = (value as? JsonPrimitive)?.takeUnless { it.isString }?.doubleOrNull?.times(scale)?.roundToInt()
        if (new == null || new !in stored) throw LaplaceException("$label: 쓸 수 없는 값입니다")
        write(new)
    }

    private fun shown(value: Int) = value.toDouble() / scale
}

/** `place` is "app", or "advanced" for what few people need. */
class SettingGroup(val title: String, val place: String, val items: List<PhoneSetting>) {
    fun toJson() = buildJsonObject {
        put("title", title)
        put("place", place)
        putJsonArray("items") { items.forEach { add(it.toJson()) } }
    }
}

/** The party of the game that recommended parties go into, and whether the story uses it on its own */
fun partySettings(prefs: PrefsCore) = listOf(
    NumberSetting(
        "recommended_party",
        "추천 파티를 넣을 자리",
        "게임의 파티 번호(1~15). 이 자리에 있던 파티는 추천 파티로 바뀝니다",
        1..15,
        prefs.recommendedParty::get,
        prefs.recommendedParty::set,
    ),
    SwitchSetting(
        "story.auto_party",
        "스토리에서 파티 자동 편성",
        "전투마다 AI가 프렌드와 내 서번트를 골라 위 자리에 넣고 출격합니다. 계정을 먼저 읽어 두어야 합니다",
        prefs.storyParties::get,
        prefs.storyParties::set,
    ),
    NumberSetting(
        "story.max_defeats",
        "스토리에서 지면 다시 도전",
        "한 전투에서 이 횟수까지, 철수하고 AI가 고른 대로 키우거나 모은 뒤 다시 도전합니다. 0이면 바로 멈춥니다",
        0..20,
        prefs.storyMaxDefeats::get,
        prefs.storyMaxDefeats::set,
    ),
    SwitchSetting(
        "story.raise",
        "AI가 종화와 QP 쓰기",
        "졌을 때 서번트 레벨을 올리는 데만 씁니다. 모자라면 요일 퀘스트를 돌아 모읍니다. 끄면 키우지도 모으지도 않습니다",
        prefs.storyRaises::get,
        prefs.storyRaises::set,
    ),
    SwitchSetting(
        "story.materials",
        "AI가 강화 재료 쓰기",
        "졌을 때 스킬 강화와 영기재림에 재료와 QP를 씁니다. 모자라면 수련장을 돌아 모읍니다. 전승결정과 성배는 쓰지 않습니다. 16:9 화면에서만 됩니다",
        prefs.storyMaterials::get,
        prefs.storyMaterials::set,
    ),
    SwitchSetting(
        "story.summon",
        "AI가 프렌드 포인트로 소환",
        "키울 방법이 더 없을 때 한 번에 최대 50회, 전투마다 세 번까지 소환합니다. 16:9 화면에서만 됩니다",
        prefs.storySummons::get,
        prefs.storySummons::set,
    ),
    SwitchSetting(
        "story.summon_quartz",
        "AI가 성정석으로 소환",
        "키울 방법이 더 없고, 이 전투에 도움이 되는 서번트가 픽업 중일 때만 30개로 11회 소환합니다. " +
            "성정석은 다른 데에는 쓰지 않습니다. 16:9 화면에서만 됩니다",
        prefs.storyQuartzSummons::get,
        prefs.storyQuartzSummons::set,
    ),
)

/** Those delays of FGA that a run of the model goes by */
fun delaySettings(prefs: PrefsCore) = listOf(
    DelaySetting(
        "delays.multiplier",
        "딜레이 배율",
        "아래 값을 포함한 모든 대기 시간에 곱합니다. 높이면 느려지고, 낮추면 빨라지는 대신 화면을 잘못 읽을 수 있습니다",
        stored = 50..200,
        scale = 100,
        unit = "배",
        usual = prefs.waitMultiplier.defaultValue,
        read = prefs.waitMultiplier::get,
        write = prefs.waitMultiplier::set,
    ),
    DelaySetting("delays.before_turn", "턴 시작 전", "전투 화면이 보인 뒤 스킬을 쓰기 전", 50..5000, prefs.waitBeforeTurn),
    DelaySetting("delays.skill_target", "스킬 대상 고르기 전", "스킬을 누른 뒤 대상 서번트를 누르기 전", 50..2000, prefs.skillDelay),
    DelaySetting("delays.before_cards", "카드 뜨기 전", "공격 버튼을 누른 뒤 카드를 고르기 전", 50..6000, prefs.waitBeforeCards),
    DelaySetting("delays.after_order_change", "오더 체인지 후", "", 0..5000, prefs.waitAfterOrderChange),
    DelaySetting("delays.servant_details", "서번트 상세 정보", "INFO 탭을 누른 뒤 읽기 전", 0..2000, prefs.servantDetailsWait),
)
