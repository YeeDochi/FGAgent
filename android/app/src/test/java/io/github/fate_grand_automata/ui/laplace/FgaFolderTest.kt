package io.github.fate_grand_automata.ui.laplace

import assertk.assertThat
import assertk.assertions.contains
import assertk.assertions.containsExactly
import assertk.assertions.containsOnly
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import assertk.assertions.isFalse
import assertk.assertions.isNull
import assertk.assertions.isTrue
import io.github.fate_grand_automata.prefs.BattleConfigFile
import io.github.fate_grand_automata.ui.laplace.FgaFolder.Pictures
import io.github.fate_grand_automata.ui.laplace.FgaFolder.Scripts
import java.io.IOException
import kotlin.test.Test

class FgaFolderTest {
    private fun file(name: String, text: String = name) =
        FolderEntry(name, isFolder = false, size = text.length.toLong()) { text.toByteArray() }

    /** The last lambda of a [FolderEntry] is what is read. */
    private fun FolderEntry(name: String, isFolder: Boolean, size: Long, read: () -> ByteArray) =
        FolderEntry(name, isFolder, size, { emptyList() }, read)

    private fun broken(name: String) = FolderEntry(name, isFolder = false, size = 1) { throw IOException("gone") }

    private fun folder(name: String, vararg entries: FolderEntry) =
        FolderEntry(name, isFolder = true, entries = { entries.toList() })

    // -- scripts
    private val added = mutableListOf<Map<String, Any>>()

    private fun script(name: String, vararg more: Pair<String, Any>) = mapOf("autoskill_name" to name, *more)

    private fun exported(values: Map<String, *>) = file("a.fga", BattleConfigFile.encode(values))

    private fun add(vararg files: FolderEntry, existing: List<Map<String, *>> = emptyList()) =
        FgaFolder.addScripts(files.toList(), existing) { added += it }

    @Test
    fun `every script of the folder is added`() {
        val bone = script("Bone", "shuffle_cards_wave" to 2)

        assertThat(add(exported(script("QP")), exported(bone))).isEqualTo(Scripts(2, 0, 0))
        assertThat(added).containsExactly(script("QP"), bone)
    }

    @Test
    fun `the same folder again adds nothing`() {
        val stored = script("QP", "battle_config_mat" to linkedSetOf("Proof", "Bone"), "use_servant_priority" to true)
        val inFile = script("QP", "battle_config_mat" to linkedSetOf("Bone", "Proof"), "use_servant_priority" to true)

        assertThat(add(exported(inFile), existing = listOf(stored))).isEqualTo(Scripts(0, 1, 0))
        assertThat(added).isEmpty()
    }

    @Test
    fun `the same script twice in the folder is added once`() {
        assertThat(add(exported(script("QP")), exported(script("QP")))).isEqualTo(Scripts(1, 1, 0))
    }

    @Test
    fun `a script that was changed since stays beside the other one`() {
        val changed = script("QP", "autoskill_cmd" to "a")

        assertThat(add(exported(script("QP", "autoskill_cmd" to "b")), existing = listOf(changed)))
            .isEqualTo(Scripts(1, 0, 0, namesakes = 1))
    }

    /** FGA never writes over an export. The older one gets another file name, but has the same name inside. */
    @Test
    fun `two exports of a script both come in, and the user is told`() {
        val result = add(exported(script("QP", "autoskill_cmd" to "a")), exported(script("QP", "autoskill_cmd" to "b")))

        assertThat(result).isEqualTo(Scripts(2, 0, 0, namesakes = 1))
        assertThat(FgaFolder.report(result, null, false)).contains("이름이 같은 다른 스크립트")
    }

    @Test
    fun `a bad file doesn't stop the others`() {
        val files = arrayOf(file("a.fga", "no script"), file("b.fga", "{}"), broken("c.fga"), exported(script("QP")))

        assertThat(add(*files)).isEqualTo(Scripts(1, 0, 3))
        assertThat(added).containsExactly(script("QP"))
    }

    @Test
    fun `only the scripts are taken from the folder`() {
        val scripts = listOf("QP.fga", "QP.FGA", "1.5배 파밍.fga", "QP.fga (1)", "QP (1).fga")
        val others = listOf("QP.png", "fga", "QP.fga.png", "record.mp4", "")
        val entries = (scripts + others).map { file(it) } + folder("old.fga")

        assertThat(FgaFolder.scripts(entries).map { it.name }).isEqualTo(scripts)
    }

    // -- pictures
    private val written = mutableMapOf<String, String>()

    private fun copy(from: List<FolderEntry>, to: List<FolderEntry> = emptyList(), replaces: Boolean = false) =
        FgaFolder.copyPictures(from, to, replaces) { name, picture -> written[name] = picture.decodeToString() }

    @Test
    fun `pictures come over with their folders`() {
        val from =
            listOf(folder("Merlin", file("1.png"), file("2.png"), file(".nomedia")), file("Mine.png"), file(".nomedia"))

        assertThat(copy(from)).isEqualTo(Pictures(3, 0, 0))
        assertThat(written.keys).containsOnly("Merlin/1.png", "Merlin/2.png", "Mine.png")
    }

    @Test
    fun `a picture that is there already is not written again`() {
        val pictures = listOf(folder("Merlin", file("1.png")), file("Mine.png"))

        assertThat(copy(pictures, pictures)).isEqualTo(Pictures(0, 0, 0))
        assertThat(written.keys).isEmpty()
    }

    @Test
    fun `another picture of the same name stays, and is told`() {
        assertThat(copy(listOf(file("Mine.png", "of FGA")), listOf(file("Mine.png", "ours"))))
            .isEqualTo(Pictures(0, 1, 0))
        assertThat(written.keys).isEmpty()
    }

    @Test
    fun `the picture of the user goes before the one that came with the app`() {
        val result = copy(listOf(file("Mine.png", "of FGA")), listOf(file("Mine.png", "usual")), replaces = true)

        assertThat(result).isEqualTo(Pictures(1, 0, 0))
        assertThat(written).isEqualTo(mapOf("Mine.png" to "of FGA"))
    }

    @Test
    fun `an empty picture is left over from a copy that broke off`() {
        assertThat(copy(listOf(file("Mine.png")), listOf(file("Mine.png", "")))).isEqualTo(Pictures(1, 0, 0))
    }

    @Test
    fun `a picture that can't be read doesn't stop the others`() {
        assertThat(copy(listOf(broken("a.png"), file("b.jpg"), file("c.png")))).isEqualTo(Pictures(1, 0, 2))
        assertThat(written.keys).containsOnly("c.png")
    }

    @Test
    fun `the folder with the pictures is found from outside and from inside`() {
        val support = listOf(folder("servant"), folder("ce"))
        val names = { entries: List<FolderEntry>? -> entries?.map { it.name } }

        assertThat(names(FgaFolder.support(listOf(file("a.fga"), folder("support", *support.toTypedArray())))))
            .isEqualTo(listOf("servant", "ce"))
        assertThat(names(FgaFolder.support(support))).isEqualTo(listOf("servant", "ce"))
        assertThat(FgaFolder.support(listOf(file("a.fga")))).isNull()
    }

    // -- what the user is told
    @Test
    fun `Command Spells are found in any wave`() {
        assertThat(FgaFolder.usesCommandSpell("a1,4,#,o2,5")).isTrue()
        assertThat(FgaFolder.usesCommandSpell("a1b,4,#,5")).isFalse()
        assertThat(FgaFolder.usesCommandSpell("")).isFalse()
        assertThat(FgaFolder.usesCommandSpell("not a command!")).isFalse()
    }

    @Test
    fun `the user is told what is missing in the folder`() {
        val none = Scripts(0, 0, 0)
        fun report(scripts: Scripts, pictures: Pictures?, isShared: Boolean = false) =
            FgaFolder.report(scripts, pictures, isShared)

        assertThat(report(none, null)).contains("서포트 사진도 없습니다")
        assertThat(report(none, Pictures(3, 0, 0))).contains("1번에서")
        assertThat(report(Scripts(2, 0, 0), null)).contains("사진은 없습니다")
        assertThat(report(Scripts(2, 0, 0), Pictures(0, 0, 0), isShared = true)).contains("같이 씁니다")
        assertThat(report(Scripts(2, 1, 1), Pictures(4, 1, 1)))
            .isEqualTo(
                "배틀 스크립트 2개를 등록했습니다. 스크립트 1개는 이미 있습니다. 스크립트 1개는 읽지 못했습니다. 서포트 사진 4장을 가져왔습니다. " +
                    "이름은 같고 내용이 다른 사진 1장은 라플라스의 것을 그대로 뒀습니다. 사진 1장은 가져오지 못했습니다",
            )
    }
}
