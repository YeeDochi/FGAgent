package io.github.fate_grand_automata.scripts

import io.github.fate_grand_automata.SupportImageKind
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.MaterialEnum
import io.github.fate_grand_automata.scripts.hud.NumberReader
import io.github.lib_automata.Pattern

interface IImageLoader {
    operator fun get(img: Images, gameServer: GameServer? = null): Pattern

    fun loadSupportPattern(kind: SupportImageKind, name: String): List<Pattern>

    fun loadMaterial(material: MaterialEnum): Pattern

    /**
     * Loads the template of a character in the numbers of the battle screen. Unlike all others, these are as big as on
     * a 1080p screenshot. The caller has to close the [Pattern].
     *
     * @param char one of [NumberReader.DIGITS] or [NumberReader.SIGNS]
     */
    fun loadBattleGlyph(char: Char): Pattern

    /**
     * Loads all pictures in a folder for the Korean server, by their names without ".png". They keep their size. The caller
     * has to close them.
     */
    fun loadPictures(folder: String, isColor: Boolean = false): Map<String, Pattern>

    fun clearImageCache()

    fun clearSupportCache()
}
