package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.imaging.DroidCvPattern
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.ColorManager
import io.github.lib_automata.Pattern
import javax.inject.Inject

class LaplacePictures @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val data: GameData,
    private val prefs: IPreferences,
    private val colorManager: ColorManager,
) : Pictures {
    private data class Key(val mark: Marks, val folder: String, val isColor: Boolean)

    /** There are only a few of them, and they are small. */
    private val marks = mutableMapOf<Key, Pattern>()

    /** Like those of FGA, they come from the folder for all servers if there is none for this one. */
    override fun get(mark: Marks): Pattern = synchronized(marks) {
        val key = Key(mark, prefs.gameServer.simple, colorManager.isColor)

        marks.getOrPut(key) {
            val folder = listOf(key.folder, GameServers.default.simple).first {
                context.assets.list(it).orEmpty().contains(mark.file)
            }
            context.assets.open("$folder/${mark.file}").use {
                DroidCvPattern(it, key.isColor, tag = "$folder/${mark.file}")
            }
        }
    }

    override fun glyph(char: Char): Pattern {
        val name = when (char) {
            ',' -> "comma"
            '%' -> "percent"
            '/' -> "slash"
            '(' -> "open"
            ')' -> "close"
            else -> char.toString()
        }

        return context.assets.open("Kr/battle_digits/$name.png").use {
            DroidCvPattern(it, isColor = false, tag = "GLYPH:$char")
        }
    }

    override fun folder(name: String, isColor: Boolean): Map<String, Pattern> =
        data.names("Kr/$name").associate { file ->
            val pattern = data.open("Kr/$name/$file").use {
                DroidCvPattern(it, isColor, tag = "$name:$file")
            }
            file.substringBeforeLast('.') to pattern
        }
}
