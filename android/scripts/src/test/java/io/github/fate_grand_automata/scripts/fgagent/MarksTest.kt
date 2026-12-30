package io.github.fate_grand_automata.scripts.fgagent

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

class MarksTest {
    @Test
    fun `there is a picture of each mark for the Korean server or for all`() {
        val missing = Marks.entries.filter { mark ->
            listOf("Kr", "En").none { File("../app/src/main/assets/$it/${mark.file}").exists() }
        }

        assertEquals(emptyList(), missing)
    }
}
