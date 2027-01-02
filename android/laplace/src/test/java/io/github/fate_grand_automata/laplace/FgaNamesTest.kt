package io.github.fate_grand_automata.laplace

import assertk.assertThat
import assertk.assertions.containsAtLeast
import assertk.assertions.hasSize
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import java.io.File
import kotlin.test.Test

/** Texts and icons of FGA stay as they are. Ours have the same names, and the resources of the app win. */
class FgaNamesTest {
    private val folders = File(FGA).listFiles().orEmpty().map { it.name }.filter { it.startsWith("values") }

    @Test
    fun `no text says the name of FGA`() {
        assertThat(folders).containsAtLeast("values", "values-ko", "values-ja")

        val missing = folders.flatMap { folder ->
            val ours = texts(File(OURS, folder))
            texts(File(FGA, folder)).filter { (name, text) -> "FGA" in LINK.replace(text, "") && name !in ours }
                .map { (name, _) -> "$folder $name" }
        }
        assertThat(missing).isEmpty()
        assertThat(folders.flatMap { texts(File(OURS, it)).filterValues { text -> "FGA" in text }.keys }).isEmpty()
    }

    @Test
    fun `our texts replace one of FGA and take the same values`() {
        // Those of the default language are what the code gives. A translation of FGA can be broken: one in Korean was only "디렉"
        val theirs = texts(File(FGA, "values"))
        val wrong = folders.flatMap { folder ->
            texts(File(OURS, folder)).filter { (name, text) -> theirs[name]?.values() != text.values() }
                .map { (name, _) -> "$folder $name" }
        }
        assertThat(wrong).isEmpty()
    }

    @Test
    fun `every icon of FGA has one of ours`() {
        val all = listOf("main", "debug", "release", "ci").flatMap { icons(File("../app/src/$it/res")) }.toSet()

        assertThat(all).hasSize(17)
        assertThat(all - icons(File(OURS)).toSet()).isEmpty()
        assertThat(texts(File("src/ci/res/values"))["app_name"]).isEqualTo("Laplace (CI)")
    }

    private fun icons(resources: File) = resources.walk().filter { it.name.startsWith("ic_launcher") }
        .filter { it.parentFile.name.startsWith("mipmap") }
        .map { it.relativeTo(resources).invariantSeparatorsPath }.toList()

    /** `fgagent.xml` is ours and only still lies there */
    private fun texts(folder: File) = folder.listFiles().orEmpty()
        .filter { it.extension == "xml" && it.name != "fgagent.xml" }
        .flatMap { TEXT.findAll(it.readText()) }.associate { it.groupValues[1] to it.groupValues[2] }

    private fun String.values() = VALUE.findAll(this).map { it.value }.toSet()

    private companion object {
        const val FGA = "../app/src/main/res"
        const val OURS = "src/main/res"
        val TEXT =
            Regex("""<(?:string|plurals) name="(\w+)"[^>]*>(.*?)</(?:string|plurals)>""", RegexOption.DOT_MATCHES_ALL)
        val VALUE = Regex("""%(\d+\$)?[sd]""")
        val LINK = Regex("""https?://\S+""")
    }
}
