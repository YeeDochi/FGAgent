package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.imaging.DroidCvPattern
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.lib_automata.Pattern
import javax.inject.Inject

class LaplacePictures @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val data: GameData,
) : Pictures {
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
