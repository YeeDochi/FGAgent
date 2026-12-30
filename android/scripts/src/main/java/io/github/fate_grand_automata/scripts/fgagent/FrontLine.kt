package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * Finds out who stands where, by comparing the servants with how they looked before.
 *
 * A "member" is the position of a servant in the party, 0-based. FGA's `ServantTracker` does about the same, but it depends on settings that only make sense for a fixed skill
 * script, and gives up on a slot when it doesn't recognize somebody.
 */
@ScriptScope
class FrontLine @Inject constructor(api: IFgoAutomataApi) :
    IFgoAutomataApi by api,
    AutoCloseable {
    private var party = emptyList<String>()
    private val front = mutableListOf<Int?>()
    private val reserve = mutableListOf<Int>()

    /** The part of the battle screen that changes when somebody else stands there */
    private val portraits = mutableMapOf<Int, Pattern>()

    /** From the details of the servants, to recognize their cards */
    private val faces = mutableMapOf<Int, Pattern>()

    /** Their cards have a ribbon */
    var support: Int? = null
        private set

    /** By slot, `null` where nobody is left */
    val members: List<Int?> get() = front

    val standing get() = FieldSlot.list.filter { front[it.index] != null }

    /** @param party names of the servants, only to know who looks the same */
    fun start(party: List<String>) {
        close()
        this.party = party
        front.clear()
        FieldSlot.list.mapTo(front) { slot -> slot.index.takeIf { it in party.indices } }
        reserve.clear()
        reserve += front.size until party.size
        support = null
    }

    /** Only call this on the battle screen. */
    fun update() {
        for (slot in FieldSlot.list) {
            if (front[slot.index] != null && isEmpty(slot)) {
                // Then nobody is left in the reserve either
                front[slot.index] = null
                reserve.clear()
            }
            val isChanged = isChanged(slot)
            val newcomer = useSameSnapIn { check(slot, isChanged) }
            if (newcomer != null) faces[newcomer] = readFace(slot)
        }
    }

    /** Nobody comes back to an empty slot, so something that covers it for a moment must not count as one. */
    private fun isEmpty(slot: FieldSlot) = (1..LOOKS).all { look ->
        if (look > 1) POLL.wait()

        !locations.battle.servantPresentRegion(slot)
            .exists(images[Images.ServantExist], similarity = PRESENT_SIMILARITY)
    }

    /** Whoever is taken for fallen never comes back, so the light of an attack must not count as somebody else. */
    private fun isChanged(slot: FieldSlot): Boolean {
        val member = front[slot.index]
        // Without anybody in reserve nobody can have come
        val looks = if (reserve.isEmpty()) 1 else LOOKS

        return member in portraits && (1..looks).all { look ->
            if (look > 1) POLL.wait()

            useSameSnapIn { !looksUnchanged(slot) || (support == member) != isSupport(slot) }
        }
    }

    private fun isSupport(slot: FieldSlot) = !prefs.treatSupportLikeOwnServant &&
        images[Images.ServantCheckSupport] in locations.battle.servantChangeSupportCheckRegion(slot)

    /** @return the member in [slot] if their face isn't known yet */
    private fun check(slot: FieldSlot, isChanged: Boolean): Int? {
        var member = front[slot.index] ?: return null

        if (member in portraits) {
            if (!isChanged) return null

            member = reserve.removeFirstOrNull() ?: run {
                messages.log(
                    ScriptLog.FgAgent("Slot ${slot.index + 1} looks unfamiliar, but nobody was left in reserve"),
                )
                return null
            }
            front[slot.index] = member
            messages.log(ScriptLog.FgAgent("Member ${member + 1} entered slot ${slot.index + 1}"))
        }
        if (member !in portraits) {
            portraits[member] = locations.battle.servantChangeCheckRegion(slot).getPattern("Member ${member + 1}")
            if (support == null && isSupport(slot)) support = member
        }

        return member.takeIf { it !in faces }
    }

    private fun readFace(slot: FieldSlot): Pattern {
        locations.battle.servantOpenDetailsClick(slot).click()
        locations.battle.servantDetailsInfoClick.click()
        prefs.servantDetailsWait.wait()

        val face = locations.battle.servantDetailsFaceCardRegion.getPattern("Face in slot ${slot.index + 1}")

        locations.battle.extraInfoWindowCloseClick.click()
        if (!locations.battle.screenCheckRegion.exists(images[Images.BattleScreen], 5.seconds)) {
            face.close()
            throw ScreenLostException("The details of a servant did not close")
        }
        250.milliseconds.wait()

        return face
    }

    /** Whether the slot still shows the servant who was seen there */
    private fun looksUnchanged(slot: FieldSlot): Boolean {
        val portrait = portraits[front[slot.index]] ?: return false

        return portrait in locations.battle.servantChangeCheckRegion(slot)
    }

    /**
     * Whether somebody else stands in [slot] than before.
     *
     * @param back 0-based position in the reserve of the one who should stand there now
     */
    fun isSwapped(slot: FieldSlot, back: Int): Boolean {
        val looksTheSame = front[slot.index]?.let { party[it] } == party[reserve[back]]

        return looksTheSame || !looksUnchanged(slot)
    }

    /** The servant looks different now. Without this, they would be taken for somebody else. */
    fun transformed(slot: FieldSlot) {
        val member = front[slot.index]
        portraits.remove(member)?.close()
        faces.remove(member)?.close()
    }

    /** @param back 0-based position in the reserve */
    fun orderChanged(slot: FieldSlot, back: Int) {
        val leaving = front[slot.index] ?: return
        front[slot.index] = reserve[back]
        reserve[back] = leaving
    }

    /** Faces of those in front, by slot */
    fun faces(): Map<Int, Pattern> = front.withIndex()
        .mapNotNull { (slot, member) -> faces[member]?.let { slot to it } }
        .toMap()

    /** The slot whose face is the most similar to something in [region], or `null` if none is similar enough */
    fun whoIsIn(region: Region, slots: Map<Int, Pattern>, similarity: Double): Int? = slots
        .mapNotNull { (slot, face) -> region.find(face, similarity)?.let { slot to it.score } }
        .maxByOrNull { it.second }
        ?.first

    override fun close() {
        (portraits.values + faces.values).forEach { it.close() }
        portraits.clear()
        faces.clear()
    }

    private companion object {
        const val PRESENT_SIMILARITY = 0.70
        const val LOOKS = 5
        val POLL = 400.milliseconds
    }
}
