package io.github.fate_grand_automata.ui.launcher

import assertk.assertThat
import assertk.assertions.isEqualTo
import kotlin.test.Test

class TypesetTest {
    @Test
    fun `every sentence begins a line`() {
        assertThat("졌습니다. 다시 해 주세요. 끝.".typeset()).isEqualTo("졌습니다.\n다시 해 주세요.\n끝.")
        // Neither of these ends one
        assertThat("No. 12는 1.5초".typeset()).isEqualTo("No. 12는 1.5초")
    }

    @Test
    fun `what belongs together stays on a line`() {
        assertThat("Lv. 80 → 90 · 보구 2".typeset()).isEqualTo("Lv.\u00A080\u00A0→\u00A090\u00A0· 보구 2")
        assertThat("사진(서번트)을".typeset()).isEqualTo("사진(서번트)\u2060을")
        assertThat("12월 31일 오후 3:53".typeset()).isEqualTo("12월\u00A031일 오후\u00A03:53")
        assertThat("못 읽었습니다".typeset()).isEqualTo("못\u00A0읽었습니다")
        assertThat("스카사하=스카디".typeset()).isEqualTo("스카사하\u2060=스카디")
    }
}
