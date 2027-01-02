package io.github.fate_grand_automata.runner

import assertk.assertThat
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import kotlin.test.Test

class RunResultTest {
    @Test
    fun `the first sentence is the title`() {
        val result = RunResult.of("전멸했습니다. 부활에 성정석은 쓰지 않았습니다. 직접 골라 주세요.", about = "1-3 용의 마녀")

        assertThat(result.title).isEqualTo("전멸했습니다")
        assertThat(result.notes).isEqualTo("1-3 용의 마녀\n부활에 성정석은 쓰지 않았습니다. 직접 골라 주세요.")
    }

    @Test
    fun `the lines after the first stay as they are`() {
        val result = RunResult.of("하려던 것:\n1. 멀린 스킬 1\n2. 보구, 아츠")

        assertThat(result.title).isEqualTo("하려던 것:")
        assertThat(result.notes).isEqualTo("1. 멀린 스킬 1\n2. 보구, 아츠")
    }

    @Test
    fun `a point inside of a name ends no sentence`() {
        assertThat(RunResult.of("No.12 Lv. 80은 처음 봅니다.").notes).isEmpty()
    }

    @Test
    fun `the notification has the rows too`() {
        val result = RunResult.of("계정을 읽었습니다.", listOf(RunResult.Row("서번트", "215기"), RunResult.Row("아이템", "163종")))

        assertThat(result.text).isEqualTo("계정을 읽었습니다\n서번트: 215기\n아이템: 163종")
    }
}
