package io.github.fate_grand_automata.runner

import assertk.assertThat
import assertk.assertions.isEmpty
import java.io.File
import kotlin.test.Test

/**
 * The texts with which [ScriptManager] says why a run has ended. The compiler sees to it that there is one for each
 * reason, but not to the texts themselves. They are read from the files, as Android isn't there to ask for them.
 */
class EndTextsTest {
    private val code =
        File("src/main/java/io/github/fate_grand_automata/runner/ScriptManager.kt").readText()
    private val used = Regex("""\bR\.string\.(\w+)""").findAll(code).toList()

    private fun texts(folder: String) = File("src/main/res/$folder").listFiles().orEmpty()
        .flatMap { TEXT.findAll(it.readText()) }.associate { it.groupValues[1] to it.groupValues[2] }

    private val english = texts("values")
    private val korean = texts("values-ko")

    /** Without it, the app shows the English one. */
    @Test
    fun `each has a Korean text for the same values`() {
        val problems = used.map { it.groupValues[1] }.distinct().filter { name ->
            val text = english.getValue(name)
            // "8 → 9" is the same everywhere
            val isWords = VALUE.replace(text, "").any(Char::isLetter)

            if (name in korean) korean.getValue(name).values() != text.values() else isWords
        }

        assertThat(problems).isEmpty()
    }

    /** With one too few, the app would crash instead of telling anything. */
    @Test
    fun `each gets as many values as it shows`() {
        val problems = used.filter { english.getValue(it.groupValues[1]).values().size != given(it.range.last + 1) }

        assertThat(problems.map { it.groupValues[1] }).isEmpty()
    }

    private fun String.values() = VALUE.findAll(this).map { it.value }.toSet()

    /** How many arguments come after the name of the text, which ends at [start] */
    private fun given(start: Int): Int {
        val rest = code.substring(start)
        if (!rest.trimStart().startsWith(",")) return 0
        var depth = 0
        val arguments = StringBuilder()
        for (c in rest) {
            if (c in ")]}" && depth-- == 0) break
            if (c in "([{") depth++
            // Only the commas between the arguments
            arguments.append(if (c == ',' && depth > 0) ' ' else c)
        }

        return arguments.split(',').count { it.isNotBlank() }
    }

    private companion object {
        val TEXT = Regex("""<string name="(\w+)"[^>]*>(.*?)</string>""", RegexOption.DOT_MATCHES_ALL)
        val VALUE = Regex("""%(\d+\$)?[sd]""")
    }
}
