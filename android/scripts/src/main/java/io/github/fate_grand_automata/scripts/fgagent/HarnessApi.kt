package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** What the scripts of Laplace can do: everything that those of FGA can, and what FGA does not know. */
interface HarnessApi : IFgoAutomataApi {
    val places: LaplaceLocations
    val talk: RunTalk
    val pictures: Pictures
}

/** The button that confirms something. In Korean it says it in two ways. */
internal fun HarnessApi.okButtons(): List<Pixels> =
    (if (prefs.gameServer is GameServer.Kr) listOf(Images.OkKR, Images.Ok) else listOf(Images.Ok))
        .map { images[it].pixels() }

@ScriptScope
class RealHarnessApi @Inject constructor(
    api: IFgoAutomataApi,
    override val places: LaplaceLocations,
    override val talk: RunTalk,
    override val pictures: Pictures,
) : HarnessApi,
    IFgoAutomataApi by api

/** What a run tells while it goes on */
interface RunTalk {
    /** What it sees and does. It goes into the log of the runs. */
    fun say(text: String)

    /** [count] cards of the account were not certain, so the user has to say in the app what they are. */
    fun unclearCards(count: Int)
}

/** Pictures of the game that only Laplace has */
interface Pictures {
    /** It is kept for all who ask for it, so nobody may close it. */
    operator fun get(mark: Marks): Pattern

    /** Whether there is a picture of it for this server. Nobody has cut all of them on every server */
    fun has(mark: Marks): Boolean

    /**
     * The template of a character in the numbers of the battle screen, as big as on a 1080p screenshot. The caller has to close it.
     *
     * @param char one of [NumberReader.DIGITS][io.github.fate_grand_automata.scripts.hud.NumberReader.DIGITS] or
     * [NumberReader.SIGNS][io.github.fate_grand_automata.scripts.hud.NumberReader.SIGNS]
     */
    fun glyph(char: Char): Pattern

    /**
     * All pictures in a folder, by their names without ".png". They keep their size. The caller has to close them.
     *
     * They are those of this server, and the Korean ones of which it has none. Icons are the same everywhere.
     */
    fun folder(name: String, isColor: Boolean = false): Map<String, Pattern>
}
