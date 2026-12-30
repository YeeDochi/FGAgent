package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.prefs.BattleConfigFile
import io.github.fate_grand_automata.scripts.models.AutoSkillAction
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand
import timber.log.Timber

/** A file or folder. @param entries what is in a folder */
class FolderEntry(
    val name: String,
    val isFolder: Boolean,
    val size: Long = 0,
    val entries: () -> List<FolderEntry> = { emptyList() },
    val read: () -> ByteArray = { error("$name is a folder") },
)

/** What an FGA leaves in the folder that it uses: battle scripts that were exported, and the pictures for finding supports. */
object FgaFolder {
    private const val SUPPORT = "support"

    /** Of the name in the settings of a script */
    private const val NAME = "autoskill_name"
    const val NOTHING = "이 폴더에는 FGA의 배틀 스크립트(.fga)도 서포트 사진도 없습니다. FGA가 쓰는 폴더를 골라 주세요"
    const val TOO_DEEP = "서포트 사진만 든 폴더입니다. 그 바깥의, FGA가 쓰는 폴더를 골라 주세요"

    /** A file that Android found to be there already may be called "name.fga (1)". */
    private val scriptName = Regex(""".*\.fga( ?\(\d+\))?""", RegexOption.IGNORE_CASE)

    fun scripts(folder: List<FolderEntry>) = folder.filter { !it.isFolder && scriptName.matches(it.name) }

    /**
     * @param known how many weren't added, because one with the same content is there already
     * @param namesakes how many of the added ones have the name of another one, like an older export of the same script
     */
    data class Scripts(val added: Int, val known: Int, val failed: Int, val namesakes: Int = 0)

    /**
     * Adds every script that isn't there yet, so the same folder can be chosen again without getting everything twice.
     * A file that can't be read doesn't stop the others.
     *
     * @param existing what the scripts that are there already export
     */
    fun addScripts(
        files: List<FolderEntry>,
        existing: List<Map<String, *>>,
        add: (Map<String, Any>) -> Unit,
    ): Scripts {
        val seen = existing.map { comparable(BattleConfigFile.decode(BattleConfigFile.encode(it))) }.toMutableSet()
        val names = existing.map { it[NAME] }.toMutableSet()
        var known = 0
        var failed = 0
        var namesakes = 0

        files.forEach { file ->
            try {
                val values = BattleConfigFile.decode(file.read().decodeToString())
                require(values.isNotEmpty()) { "The file has no settings" }

                if (comparable(values) in seen) {
                    ++known
                } else {
                    add(values)
                    seen += comparable(values)
                    if (!names.add(values[NAME])) ++namesakes
                }
            } catch (e: Exception) {
                Timber.w(e, "A battle script can't be imported")
                ++failed
            }
        }

        return Scripts(files.size - known - failed, known, failed, namesakes)
    }

    /** The lists in the files are sets, which have no order. */
    private fun comparable(values: Map<String, Any>) = values.mapValues { (_, value) ->
        if (value is Collection<*>) value.toSet() else value
    }

    /** The folder with the pictures. The user may also have chosen that one itself. */
    fun support(folder: List<FolderEntry>): List<FolderEntry>? =
        folder.find { it.isFolder && it.name == SUPPORT }?.entries?.invoke() ?: folder.takeIf(::isSupport)

    /** Whether this is the folder with the pictures, and not the one around it */
    fun isSupport(folder: List<FolderEntry>) = folder.any { it.isFolder && it.name in listOf("servant", "ce") }

    /** @param different how many stay as they are here, although there is another picture of the same name */
    data class Pictures(val added: Int, val different: Int, val failed: Int) {
        operator fun plus(other: Pictures) =
            Pictures(added + other.added, different + other.different, failed + other.failed)
    }

    /**
     * Copies the pictures of one kind that aren't there yet.
     *
     * @param from a picture is a file, or a folder with several of them
     * @param replaces whether different ones are taken too. For a folder that has only the usual ones of the app.
     * @param write gets the name, with the folder in front: "Merlin/a.png"
     */
    fun copyPictures(
        from: List<FolderEntry>,
        to: List<FolderEntry>,
        replaces: Boolean,
        write: (String, ByteArray) -> Unit,
    ): Pictures {
        val there = files(to).associate { (name, file) -> name to file.size }
        var added = 0
        var different = 0
        var failed = 0

        files(from).forEach { (name, file) ->
            // One without content is left over from a copy that broke off
            val size = there[name]?.takeIf { it > 0 }
            when {
                size == file.size -> Unit

                size != null && !replaces -> ++different

                else -> try {
                    // FGA only makes these, and everything is stored as one
                    require(name.endsWith(".png", ignoreCase = true)) { "$name is not a PNG" }
                    // All of it first, so that nothing is left behind if it can't be read
                    write(name, file.read())
                    ++added
                } catch (e: Exception) {
                    Timber.w(e, "The picture $name can't be copied")
                    ++failed
                }
            }
        }

        return Pictures(added, different, failed)
    }

    private fun files(entries: List<FolderEntry>) = entries.flatMap { entry ->
        when {
            !entry.isFolder -> listOf(entry.name to entry)
            else -> entry.entries().filterNot { it.isFolder }.map { "${entry.name}/${it.name}" to it }
        }
    }.filterNot { (name, _) -> "nomedia" in name.lowercase() }

    /** Laplace never uses Command Spells, so the run stops there. What can't be read is told by FGA itself. */
    fun usesCommandSpell(command: String) = try {
        AutoSkillCommand.parse(command).stages.flatten().flatten().any { it is AutoSkillAction.CommandSpell }
    } catch (e: Exception) {
        Timber.d(e, "Not a skill command: $command")
        false
    }

    /**
     * What to tell the user.
     *
     * @param pictures `null` if the folder has none
     * @param isShared whether Laplace uses the same folder, so that nothing had to be copied
     */
    fun report(scripts: Scripts, pictures: Pictures?, isShared: Boolean): String {
        val isWithoutScripts = scripts == Scripts(0, 0, 0)
        if (isWithoutScripts && pictures == null) return NOTHING

        return listOfNotNull(
            when {
                isWithoutScripts -> "배틀 스크립트(.fga)는 없습니다. 1번에서 이 폴더로 내보낸 뒤 다시 고르세요"
                scripts.added > 0 -> "배틀 스크립트 ${scripts.added}개를 등록했습니다"
                else -> "새로 등록한 배틀 스크립트가 없습니다"
            },
            "그중 ${scripts.namesakes}개는 이름이 같은 다른 스크립트가 있어 따로 등록했습니다".takeIf { scripts.namesakes > 0 },
            "스크립트 ${scripts.known}개는 이미 있습니다".takeIf { scripts.known > 0 },
            "스크립트 ${scripts.failed}개는 읽지 못했습니다".takeIf { scripts.failed > 0 },
            when {
                pictures == null -> "서포트 사진은 없습니다. FGA가 쓰는 폴더도 골라 주세요"
                isShared -> "서포트 사진은 이 폴더의 것을 같이 씁니다"
                pictures.added > 0 -> "서포트 사진 ${pictures.added}장을 가져왔습니다"
                else -> "새로 가져온 서포트 사진이 없습니다"
            },
            pictures?.different?.takeIf { it > 0 }?.let { "이름은 같고 내용이 다른 사진 ${it}장은 라플라스의 것을 그대로 뒀습니다" },
            pictures?.failed?.takeIf { it > 0 }?.let { "사진 ${it}장은 가져오지 못했습니다" },
        ).joinToString(". ")
    }
}
