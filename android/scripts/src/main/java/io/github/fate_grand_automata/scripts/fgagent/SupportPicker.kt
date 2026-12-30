package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import kotlin.math.abs

/** What [SupportPicker] can see and do in the support list. [LiveSupportList] is the real one. */
interface SupportList {
    /** Shows the supports of [tab] from the first one. `false` if there are none. */
    fun open(tab: SupportClass): Boolean

    /** Shows the next ones. */
    fun scrollDown()

    /** Those in view whose level can be read */
    fun look(): List<Support>

    /** Classes that are good against the enemies of this quest */
    fun goodClasses(): List<SupportClass>
}

/** Knows which battle comes, and which friend is the best one for it. */
interface FriendChooser {
    /**
     * The class tabs to look at, in this order. The first question, and nobody is chosen without an answer to it.
     *
     * @param good those that the game marks as good against the enemies
     * @return `null` if nobody knows whom to look for
     */
    fun tabs(good: List<SupportClass>): List<SupportClass>?

    /** @return one of [friends] if looking for a better one is not worth the time */
    fun chooseAtOnce(friends: List<StoryFriend>): StoryFriend?

    /** @return the best one of all [friends], `null` if none can be told apart from the others */
    fun choose(friends: List<StoryFriend>): StoryFriend?

    /** Somebody else was picked than the one who was chosen. */
    fun forget()
}

/** `null` if it isn't certain who that is */
internal val Support.friend get() = servant?.let { StoryFriend(it.collectionNo, level) }

/**
 * Finds the support for a story battle: the one that [chooser] wants, or without it the one who is the most likely to win.
 *
 * It looks through all and the tabs of two classes, until somebody is good enough.
 */
class SupportPicker(private val list: SupportList, private val chooser: FriendChooser? = null) {
    private class Found(val support: Support, val tab: SupportClass, val depth: Int)

    /** Who is in view now */
    private var inView = emptyList<Support>()

    /** @return somebody who is in view now, or `null` if nobody could be read */
    fun pick(): Support? {
        if (!show(SupportClass.All, 0) || inView.isEmpty()) return null

        val good = list.goodClasses()
        val wanted = chooser?.tabs(good)
        val chooser = this.chooser.takeIf { wanted != null }
        val tabs = wanted ?: (good.take(GOOD_TABS) + SupportClass.All)
        val seen = mutableListOf<Found>()
        tabs.forEachIndexed { i, tab ->
            lookThrough(tab, isOpen = i == 0 && tab == SupportClass.All) { depth ->
                val known = seen.friends()
                seen += inView.map { Found(it, tab, depth) }
                val best = if (chooser == null) {
                    inView.strongest()?.takeIf { it.strength >= Support.ENOUGH }
                } else {
                    (inView.mapNotNull { it.friend }.distinct() - known).ifEmpty { null }
                        ?.let(chooser::chooseAtOnce)
                        ?.let { inView.strongest(it) }
                }
                if (best != null) return best
            }
        }
        if (seen.isEmpty()) return null

        val friend = seen.friends().ifEmpty { null }?.let { chooser?.choose(it) }
        if (friend != null) {
            find(friend, seen.filter { it.support.friend == friend })?.let { return it }
            chooser?.forget()
        }

        // Go back to where the strongest one was
        val best = seen.maxBy { it.support.strength }
        val isBack = (0..best.depth).all { show(best.tab, it) }

        return if (isBack) inView.strongest() else null
    }

    /** Somebody to get to the party screen with, only to look at the party there. `null` if nobody could be read */
    fun pickAnybody() = if (show(SupportClass.All, 0)) inView.strongest() else null

    /**
     * Shows the supports of [tab], one view after the other. The guests of the story come first on all of them, so views with
     * nobody else don't count.
     *
     * @param isOpen whether the first view is there already
     */
    private inline fun lookThrough(tab: SupportClass, isOpen: Boolean, onView: (depth: Int) -> Unit) {
        var looks = 0
        for (depth in 0 until LOOKS_PER_TAB + GUEST_LOOKS) {
            val before = inView
            if (!(isOpen && depth == 0) && !show(tab, depth)) return
            // An empty list, or the end of it
            if (if (depth == 0) inView.isEmpty() else inView.isSameView(before)) return

            onView(depth)
            if (inView.isEmpty() || inView.any { !it.isGuest }) looks++
            if (looks == LOOKS_PER_TAB) return
        }
    }

    /**
     * The list does not stop at the same place every time, so this looks after each step, and goes one further than before.
     *
     * @param places where this friend was seen
     */
    private fun find(friend: StoryFriend, places: List<Found>): Support? {
        inView.strongest(friend)?.let { return it }

        for (place in places.sortedBy { it.depth }.distinctBy { it.tab }) {
            for (depth in 0..place.depth + 1) {
                if (!show(place.tab, depth)) break
                inView.strongest(friend)?.let { return it }
                if (inView.isEmpty() && depth == 0) break
            }
        }

        return null
    }

    /** @return `false` if nobody is on this tab */
    private fun show(tab: SupportClass, depth: Int): Boolean {
        val isThere = if (depth == 0) {
            list.open(tab)
        } else {
            list.scrollDown()
            true
        }
        inView = if (isThere) list.look() else emptyList()

        return isThere
    }

    private fun List<Found>.friends() = mapNotNull { it.support.friend }.distinct()

    private fun List<Support>.strongest() = maxByOrNull { it.strength }

    private fun List<Support>.strongest(friend: StoryFriend) = filter { it.friend == friend }.strongest()

    /** Whether the list has not moved, because this is its end */
    private fun List<Support>.isSameView(before: List<Support>) = size == before.size &&
        zip(before).all { (now, old) ->
            now.friend == old.friend && now.level == old.level && now.isGuest == old.isGuest &&
                abs(now.place.y - old.place.y) < STANDS_STILL
        }

    private companion object {
        /** How many classes are looked at if the game marks many of them */
        const val GOOD_TABS = 2

        /** That is to scroll down four times. */
        const val LOOKS_PER_TAB = 5

        /** So many views with only guests don't count. */
        const val GUEST_LOOKS = 3

        /** In script coordinates. A row has 400. */
        const val STANDS_STILL = 40
    }
}
