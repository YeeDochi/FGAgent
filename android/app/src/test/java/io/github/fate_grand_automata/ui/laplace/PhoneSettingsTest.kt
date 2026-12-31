package io.github.fate_grand_automata.ui.laplace

import assertk.assertThat
import assertk.assertions.isEqualTo
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertFailsWith

class PhoneSettingsTest {
    private var stored = 500
    private val setting = DelaySetting(
        "delays.x", "턴 시작 전", "", 50..5000, scale = 1000, unit = "초", usual = 500, read = { stored }, write = {
            stored =
                it
        },
    )

    @Test
    fun delaysAreShownInSeconds() {
        stored = 1250
        val json = setting.toJson()

        assertThat(json.getValue("value").jsonPrimitive.double).isEqualTo(1.25)
        assertThat(json.getValue("default").jsonPrimitive.double).isEqualTo(0.5)
        assertThat(json.getValue("min").jsonPrimitive.double).isEqualTo(0.05)
        assertThat(json.getValue("max").jsonPrimitive.double).isEqualTo(5.0)
    }

    @Test
    fun onlyOneOfTheOptionsCanBeChosen() {
        var now = "a"
        val setting = ChoiceSetting("x", "모델", "", { mapOf("a" to "A", "b" to "B") }, { now }, { now = it })

        setting.change(JsonPrimitive("b"))
        assertThat(setting.toJson().getValue("value").jsonPrimitive.content).isEqualTo("b")
        for (wrong in listOf(JsonPrimitive("c"), JsonPrimitive(1), JsonNull, null)) {
            assertFailsWith<LaplaceException> { setting.change(wrong) }
        }
        assertThat(now).isEqualTo("b")
    }

    @Test
    fun aChangeIsStoredAsFgaDoes() {
        setting.change(JsonPrimitive(0.55))
        assertThat(stored).isEqualTo(550)

        setting.change(JsonPrimitive(5))
        assertThat(stored).isEqualTo(5000)
    }

    @Test
    fun whatIsOutOfTheLimitsChangesNothing() {
        listOf(
            JsonPrimitive(0.04),
            JsonPrimitive(5.01),
            JsonPrimitive("1"),
            JsonPrimitive(true),
            JsonNull,
            null,
        ).forEach {
            assertFailsWith<LaplaceException>("$it") { setting.change(it) }
        }
        assertThat(stored).isEqualTo(500)
    }

    @Test
    fun aSwitchIsOnOrOff() {
        var isOn = true
        val switch = SwitchSetting("story.auto_party", "파티 자동 편성", "", { isOn }, { isOn = it })
        assertThat(switch.toJson()["kind"]?.jsonPrimitive?.content).isEqualTo("switch")

        switch.change(JsonPrimitive(false))
        for (wrong in listOf(JsonPrimitive(1), JsonPrimitive("true"), JsonNull, null)) {
            assertFailsWith<LaplaceException>("$wrong") { switch.change(wrong) }
        }
        assertThat(isOn).isEqualTo(false)
    }

    @Test
    fun aNumberIsWholeAndWithinItsLimits() {
        var party = 15
        val number = NumberSetting("recommended_party", "추천 파티를 넣을 자리", "", 1..15, { party }, { party = it })
        listOf(JsonPrimitive(0), JsonPrimitive(16), JsonPrimitive(2.5), JsonPrimitive("3"), JsonNull, null).forEach {
            assertFailsWith<LaplaceException>("$it") { number.change(it) }
        }
        assertThat(party).isEqualTo(15)

        number.change(JsonPrimitive(1))
        assertThat(party).isEqualTo(1)
        assertThat(number.toJson().getValue("value").jsonPrimitive.int).isEqualTo(1)
    }
}
