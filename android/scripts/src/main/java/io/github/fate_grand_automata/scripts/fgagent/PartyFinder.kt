package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.ServantInfo
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import java.util.Locale
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds

/** Finds out from the screen who fights, so that nobody has to say so. */
@ScriptScope
class PartyFinder @Inject constructor(
    api: HarnessApi,
    private val files: AiFiles,
    private val hud: BattleHudReader,
    private val reads: BattleReads,
) : HarnessApi by api {
    private val marks by lazy { pictures("marks") }
    private val cardPlaces by lazy { PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code")) }

    /** To recognise Mystic Codes */
    val mysticCodes by lazy { MysticCodeBook(pictures("mystic_codes")) }
    private val craftEssences by lazy { pictures("ces") }

    /** Before and after all limit breaks, with a "+" between them */
    val craftEssenceKeys get() = craftEssences.keys
    private val cards by lazy {
        PartyCardReader(
            faces = files.faces,
            craftEssences,
            mysticCodes,
            limitBreak = marks.getValue("limit_break"),
            cardPlaces,
        )
    }

    /** Reads the places and levels on the party screen */
    val partyScreen by lazy {
        PartyScreenReader(
            pictures("party_digits"),
            cardPlaces,
            PartyNumberReader(pictures("party_stat_digits"), pictures("party_level_digits"), reads),
        )
    }
    private val figures by lazy {
        BattleFigures(
            FigureFinder(files.faces, FigureFinder.BATTLE),
            BattleNameReader(files.battleNames).takeIf { hud.isSupported },
        )
    }

    private fun pictures(folder: String) =
        pictures.folder(folder).mapValues { (_, picture) -> picture.use(Pattern::pixels) }

    /** What the log said last about those who weren't recognised. The same party is read several times in a row. */
    private var lastUnsure = emptyList<String>()

    private val thisRun = PartyOfRun()

    /** @param party as the party screen has just shown it */
    fun remember(party: BattleSetup) {
        thisRun.see(party)
        files.remember(party)
    }

    /** @param places those with a servant on the party [screen] */
    fun onPartyScreen(screen: Pixels, places: List<Int>): PartyCards {
        val unsure = mutableListOf<String>()
        val party = cards.read(screen, locations.scriptArea.center.x, places) { place, figure ->
            val name = files.tables.find(figure.name)?.name ?: figure.name
            unsure += "Place ${place + 1} is nobody who is known. The most similar is $name with " +
                "${figure.score.toText()}, ${figure.lead.toText()} ahead of the next"
        }
        if (unsure != lastUnsure) unsure.forEach(::log)
        lastUnsure = unsure

        return party
    }

    /** The middle of the button for the Master Equipment on a party screen. `null` if there is none, as while a party is changed */
    fun equipmentButton(picture: MenuPicture) = cardPlaces.equipmentButton(picture)

    /** The one of the party on the party [screen]. `null` if it isn't certain, or the model doesn't know it */
    fun mysticCode(screen: Pixels) = cards.mysticCode(screen)

    private fun Double.toText() = String.format(Locale.ROOT, "%.2f", this)

    /**
     * For a battle that was already going on: the party that was last seen on the party screen, or the one in
     * [AiFiles.setup], with the servants in front who are there now. If it was another one, nobody knows who is in the back.
     *
     * @param isNewSupport whether a support was chosen since, but no party screen came
     * @param picked who that was, if it is known
     */
    fun inBattle(isNewSupport: Boolean = false, picked: ServantInfo? = null): BattleSetup {
        fun names(servants: List<String?>) = servants.joinToString {
            it?.let(files.tables::find)?.name ?: it
                ?: BattlePlan.UNKNOWN
        }

        if (isNewSupport) thisRun.onNewSupport()
        val lastParty = thisRun.seen ?: files.lastParty()
        val seen = front()
        val front = names(seen, lastParty.takeUnless { isNewSupport }, picked, files.tables)
        val support = seen.indexOfFirst { it.isSupport }.takeIf { it >= 0 }
        val party = listOfNotNull(lastParty, files.setup())
            .firstNotNullOfOrNull { it.withFront(front, files.tables, support) }
            ?: lastParty?.takeIf { isNewSupport }?.withNewSupport(front, files.tables)
        for ((slot, one) in seen.withIndex()) {
            if (one.isByName) {
                log(
                    "Slot ${slot + 1} looks the most like ${names(listOf(one.closest))}, " +
                        "but the name there is that of ${names(listOf(one.name))}",
                )
            }
            if (one.isSupport && one.name == null) {
                log(
                    "The support in slot ${slot + 1} is not clear, most like ${names(listOf(one.closest))}. " +
                        "So it is ${front[slot]?.let(files.tables::find)?.name ?: "nobody who is known"}",
                )
            }
        }
        log(
            "In front: ${names(front)}. " +
                if (party == null) "This is no party that was seen before" else "The party is ${names(party.party)}",
        )

        return party?.let { thisRun.known(it, support) } ?: BattleSetup(
            party =
            front.map {
                it ?: BattlePlan.UNKNOWN
            } + List(BattlePlan.PARTY_SIZE - front.size) { BattlePlan.UNKNOWN },
        )
    }

    /** At the start of a battle the figures come up a moment after the rest of the screen, so it may look again. */
    private fun front(): List<InFront> {
        var front = emptyList<InFront>()
        for (look in 1..LOOKS) {
            val screen = hud.screenshot()
            val present = FieldSlot.list.map(::isPresent)
            front = FieldSlot.list.zip(present) { slot, isPresent ->
                if (isPresent) whoIsIn(screen, slot) else InFront(null, null, isSupport = false)
            }
            if (present.any { it } &&
                front.zip(present).all { (one, isPresent) -> one.name != null || !isPresent }
            ) {
                break
            }
            if (look < LOOKS) LOOK_WAIT.wait()
        }

        return front
    }

    private fun isPresent(slot: FieldSlot) = locations.battle.servantPresentRegion(slot)
        .exists(images[Images.ServantExist], similarity = PRESENT_SIMILARITY)

    private fun whoIsIn(screen: Pixels, slot: FieldSlot): InFront {
        val figure = figures.find(screen, hud.layout, slot.index)

        return InFront(
            name = figure.name,
            closest = figure.closest,
            isByName = figure.isByName,
            isSupport = images[Images.ServantCheckSupport] in locations.battle.servantChangeSupportCheckRegion(slot),
        )
    }

    private fun log(text: String) = talk.say(text)

    /**
     * What a slot of the battle screen shows.
     *
     * @param name `null` if it isn't certain
     * @param closest whose face is the most similar, however little that is
     * @param isByName whether it was the name below them that told, and not the figure
     */
    internal class InFront(
        val name: String?,
        val closest: String?,
        val isSupport: Boolean,
        val isByName: Boolean = false,
    )

    internal companion object {
        private const val PRESENT_SIMILARITY = 0.70
        private const val LOOKS = 4
        private val LOOK_WAIT = 700.milliseconds

        /**
         * Who is in front, by slot. A support who isn't certain is the one that was [picked], or the one in [lastParty] if the
         * figure looks more like them than like all others. Some costumes look different in a battle.
         */
        fun names(
            seen: List<InFront>,
            lastParty: BattleSetup?,
            picked: ServantInfo?,
            tables: ServantTables,
        ): List<String?> = seen.mapIndexed { slot, one ->
            when {
                one.name != null || !one.isSupport -> one.name

                picked != null -> "${picked.id}"

                else -> lastParty?.party?.getOrNull(slot)
                    ?.takeIf { one.closest != null && tables.looksLike(one.closest, it) }
            }
        }
    }
}
