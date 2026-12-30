package io.github.fate_grand_automata.scripts.safety

import java.io.File
import java.security.MessageDigest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * Laplace uses FGA, and FGA does not know Laplace, see `docs/FGA_ON_TOP_PLAN.md`.
 *
 * `fga-files.txt` has every file of the FGA below us with its hash in git. `fga-changed.txt` has those
 * that are not like that here, and those that use something of ours. Both parts should only get shorter.
 */
class OneDirectionTest {
    private val fga = File(ROOT, "fga-files.txt").readLines().filter { it.isNotBlank() && !it.startsWith("#") }
        .associate { line -> line.substringAfter('\t') to line.substringBefore('\t') }

    private val changed = File(ROOT, "fga-changed.txt").readLines().map { it.trim() }
        .filter { it.isNotEmpty() && !it.startsWith("#") }

    @Test
    fun `only the files on the list differ from FGA`() {
        val now = fga.mapNotNull { (path, hash) ->
            val file = File(ROOT, path)
            when {
                !file.exists() -> "gone $path"
                hashOf(file.readBytes()) != hash -> "changed $path"
                else -> null
            }
        }

        assertSame(now, changed.filterNot { it.startsWith("knows ") })
    }

    @Test
    fun `only the files on the list know Laplace`() {
        val sources = SOURCES.flatMap { root -> File(ROOT, root).walk().filter { it.extension == "kt" } }
            .associate { it.relativeTo(File(ROOT)).invariantSeparatorsPath to it.readText().replace(COMMENT, "") }
        val (theirs, ours) = sources.entries.partition { it.key in fga }
        assertTrue(theirs.size > 200 && ours.size > 100, "${theirs.size} of FGA, ${ours.size} of Laplace")

        val names = ours.flatMap { (_, code) -> declaredIn(code).map { packageOf(code) to it } }
            .groupBy({ it.first }, { it.second })
        val now = theirs.filter { (_, code) -> usesAny(code, names) }.map { "knows ${it.key}" }

        assertSame(now, changed.filter { it.startsWith("knows ") })
    }

    @Test
    fun `finds what is used`() {
        val ours = mapOf("a.laplace" to listOf("Fence", "slide"), "a.run" to listOf("RunLog"))

        assertTrue(usesAny("package a.run\nimport a.laplace.Fence\n", ours))
        assertTrue(usesAny("package a.run\nimport a.laplace.*\n", ours))
        assertTrue(usesAny("package a.run\nval log = RunLog()", ours))
        assertTrue(usesAny("package a.run\nval x = a.laplace.slide()", ours))
        assertTrue(!usesAny("package a.other\nval log = RunLog()", ours))
        assertTrue(!usesAny("package a.run\nimport a.laplace.FenceOfOthers\n", ours))
        assertEquals(
            listOf("Fence", "slide", "Kind", "LIMIT"),
            declaredIn(
                "internal class Fence {\n    val inner = 1\n}\n" +
                    "fun Swiper.slide() = 1\nenum class Kind\nconst val LIMIT = 9",
            ),
        )
    }

    /** Names what is new and what may leave the list, as the lists are long */
    private fun assertSame(now: List<String>, listed: List<String>) {
        assertEquals(emptyList(), now.sorted() - listed.toSet(), "Not in fga-changed.txt")
        assertEquals(emptyList(), listed.sorted() - now.toSet(), "No longer true, take it out of fga-changed.txt")
    }

    private fun usesAny(code: String, ours: Map<String, List<String>>): Boolean {
        val here = packageOf(code)
        val words = WORD.findAll(code).mapTo(mutableSetOf()) { it.value }

        return ours.any { (pack, names) ->
            "import $pack.*" in code.lines() ||
                names.any { it in words && (pack == here || Regex("\\b${Regex.escape("$pack.$it")}\\b") in code) }
        }
    }

    private fun packageOf(code: String) = PACKAGE.find(code)?.groupValues?.get(1).orEmpty()

    private fun declaredIn(code: String) = DECLARED.findAll(code).map { it.groupValues[1] }.toList()

    /** The hash that git gives a file. Git keeps texts with LF, on Windows they may have CRLF here. */
    private fun hashOf(bytes: ByteArray): String {
        val isText = bytes.take(GIT_LOOKS_AT).none { it == 0.toByte() }
        val latin = Charsets.ISO_8859_1
        val content = if (isText) bytes.toString(latin).replace("\r\n", "\n").toByteArray(latin) else bytes
        val digest = MessageDigest.getInstance("SHA-1")
        digest.update("blob ${content.size}\u0000".toByteArray())

        return digest.digest(content).joinToString("") { "%02x".format(it) }
    }

    private companion object {
        const val ROOT = ".."
        const val GIT_LOOKS_AT = 8000
        val SOURCES = listOf("app", "prefs", "scripts", "libautomata").map { "$it/src/main/java" }
        val COMMENT = Regex("""/\*[\s\S]*?\*/|//.*""")
        val WORD = Regex("""\w+""")
        val PACKAGE = Regex("""(?m)^package ([\w.]+)""")
        const val MODIFIERS = "internal|public|abstract|open|sealed|data|enum|annotation|value|inline|const|suspend|fun"
        const val KINDS = "class|interface|object|fun|val|var|typealias"
        val DECLARED = Regex("""(?m)^(?:@\S+ )*(?:(?:$MODIFIERS) )*(?:$KINDS) (?:<[^>]*> )?(?:[\w<>?*, ]+\.)?(\w+)""")
    }
}
