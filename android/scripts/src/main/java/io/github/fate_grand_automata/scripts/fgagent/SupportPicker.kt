package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend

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
    /** @return one of [friends], `null` if none can be told apart from the others */
    fun choose(friends: List<StoryFriend>): StoryFriend?

    /** Somebody else was picked than the one who was chosen. */
    fun forget()
}

/** `null` if it isn't certain who that is */
internal val Support.friend get() = servant?.let { StoryFriend(it.collectionNo, level) }

/**
 * Finds the support for a story battle: the one that [chooser] wants, or without it the one who is the most likely to win.
 *
 * It only looks at the first ones of each tab, because the game sorts the list by level and most of a beginner's friends
 * are strong enough. This is a port of `_pick_story_support` in `harness/navigator.py` in FGAgent.
 */
class SupportPicker(private val list: SupportList, private val chooser: FriendChooser? = null) {
    private class Found(val support: Support, val tab: SupportClass, val depth: Int)

    /** @return somebody who is in view now, or `null` if nobody could be read */
    fun pick(): Support? {
        if (!list.open(SupportClass.All) || list.look().isEmpty()) return null

        val seen = mutableListOf<Found>()
        for (tab in list.goodClasses().take(GOOD_TABS) + SupportClass.All) {
            for (depth in 0 until LOOKS_PER_TAB) {
                if (!show(tab, depth)) break

                val found = list.look()
                if (found.isEmpty() && depth == 0) break
                seen += found.map { Found(it, tab, depth) }
                val best = found.strongest()
                if (chooser == null && best != null && best.strength >= Support.ENOUGH) return best
            }
        }
        if (seen.isEmpty()) return null

        val friend = chooser?.choose(seen.mapNotNull { it.support.friend }.distinct())
        if (friend != null) {
            val tabs = seen.filter { it.support.friend == friend }.map { it.tab }.distinct()
            tabs.firstNotNullOfOrNull { find(friend, it) }?.let { return it }
            chooser.forget()
        }

        // Go back to where the strongest one was
        val best = seen.maxBy { it.support.strength }
        val isBack = (0..best.depth).all { show(best.tab, it) }

        return if (isBack) list.look().strongest() else null
    }

    /** The list does not stop at the same place every time, so this looks after each step, and goes one further than before. */
    private fun find(friend: StoryFriend, tab: SupportClass): Support? {
        for (depth in 0..LOOKS_PER_TAB) {
            if (!show(tab, depth)) return null
            list.look().filter { it.friend == friend }.strongest()?.let { return it }
        }

        return null
    }

    private fun show(tab: SupportClass, depth: Int): Boolean {
        if (depth == 0) return list.open(tab)
        list.scrollDown()

        return true
    }

    private fun List<Support>.strongest() = maxByOrNull { it.strength }

    private companion object {
        /** How many classes are looked at if the game marks many of them */
        const val GOOD_TABS = 2
        const val LOOKS_PER_TAB = 2
    }
}
