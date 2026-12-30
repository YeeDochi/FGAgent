package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.LaplaceLocations
import io.github.fate_grand_automata.scripts.locations.Locations
import io.github.fate_grand_automata.scripts.models.EnemyTarget
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Location
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import javax.inject.Provider

/** This touch would have done something in a rehearsal, so it was not made. */
class RehearsalException(message: String) : IllegalStateException(message)

/**
 * In a rehearsal, only touches that look something up in a battle reach the game: the details of a servant, the windows with the
 * buffs, and the card screen. All others end the run. It doesn't matter who wants to make them, so nothing can be done by mistake.
 */
@ScriptScope
class RehearsalFence @Inject constructor(
    private val prefs: IPreferences,
    // They need the Clicker themselves
    private val places: Provider<Locations>,
    private val ours: Provider<LaplaceLocations>,
) {
    private val battle get() = places.get().battle

    private val isOn get() = prefs.isRehearsal && prefs.scriptMode == ScriptModeEnum.AiBattle

    private val taps by lazy {
        FieldSlot.list.map { battle.servantOpenDetailsClick(it) }.toSet() + setOf(
            battle.servantDetailsInfoClick,
            ours.get().servantDetailsBuffsClick,
            battle.extraInfoWindowCloseClick,
            battle.attackClick,
            places.get().attack.backClick,
        )
    }

    /** A tap on an enemy makes it the target, but a long touch only shows its details. */
    private val holds by lazy { EnemyTarget.list.map { battle.locate(it) }.toSet() }

    /** @throws RehearsalException if it is a rehearsal and this would do something */
    fun checkTap(at: Location) = check(at, isAllowed = { at in taps })

    fun checkHold(at: Location) = check(at, isAllowed = { at in holds })

    fun checkSwipe(from: Location) = check(from, isAllowed = { from == ours.get().buffListSwipeFrom })

    private fun check(at: Location, isAllowed: () -> Boolean) {
        if (isOn && !isAllowed()) throw RehearsalException("Nothing is done in a rehearsal, so $at was not touched")
    }
}
