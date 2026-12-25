package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.skill1
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** Finds out from the screen who fights, so that nobody has to say so. */
@ScriptScope
class PartyFinder @Inject constructor(
    api: IFgoAutomataApi,
    private val files: AiFiles,
    private val hud: BattleHudReader,
) : IFgoAutomataApi by api {
    private val cards by lazy {
        PartyCardReader(
            faces = files.faces,
            craftEssences = pictures("ces"),
            mysticCodes = pictures("mystic_codes"),
            limitBreak = pictures("marks").getValue("limit_break"),
        )
    }

    /** Reads the places and levels on the party screen */
    val partyScreen by lazy { PartyScreenReader(pictures("party_digits")) }
    private val figures by lazy { FigureFinder(files.faces, FigureFinder.BATTLE) }

    private fun pictures(folder: String) =
        images.loadPictures(folder).mapValues { (_, picture) -> picture.use(Pattern::pixels) }

    /** @param places those with a servant on the party [screen] */
    fun onPartyScreen(screen: Pixels, places: List<Int>) = cards.read(screen, locations.scriptArea.center.x, places)

    /**
     * For a battle that was already going on: the party that was last seen on the party screen, or the one in
     * [AiFiles.setup], with the servants in front who are there now. If it was another one, nobody knows who is in the back.
     */
    fun inBattle(): BattleSetup {
        val screen = hud.screenshot()
        val front = FieldSlot.list.map { slot -> if (isPresent(slot)) whoIsIn(screen, slot) else null }
        val known = listOfNotNull(files.lastParty(), files.setup())
        val party = known.firstNotNullOfOrNull { it.withFront(front, files.tables) }
        fun names(servants: List<String?>) = servants.joinToString {
            it?.let(files.tables::find)?.name ?: it
                ?: BattlePlan.UNKNOWN
        }
        log(
            "In front: ${names(front)}. " +
                if (party == null) "This is no party that was seen before" else "The party is ${names(party.party)}",
        )

        return party ?: BattleSetup(
            party =
            front.map {
                it ?: BattlePlan.UNKNOWN
            } + List(BattlePlan.PARTY_SIZE - front.size) { BattlePlan.UNKNOWN },
        )
    }

    private fun isPresent(slot: FieldSlot) = locations.battle.servantPresentRegion(slot)
        .exists(images[Images.ServantExist], similarity = PRESENT_SIMILARITY)

    private fun whoIsIn(screen: Pixels, slot: FieldSlot): String? {
        val skill = locations.battle.locate(slot.skill1())
        val figure = figures.find(screen, skill.x * SCRIPT_TO_IMAGE, skill.y * SCRIPT_TO_IMAGE)

        return figure.name.takeIf { figure.isSure }
    }

    private fun log(text: String) = messages.log(ScriptLog.FgAgent(text))

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5
        const val PRESENT_SIMILARITY = 0.70
    }
}
