package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.known
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Everything that is known about the enemies of a battle before it begins: those of the quest that this run has opened, or of all
 * quests if somebody else has started it.
 */
@ScriptScope
class KnownBattles @Inject constructor(private val decks: DeckFiles, private val parties: StoryParties) {
    private val others by lazy { decks.sideQuests.let { all -> all.quests.flatMap { it.battles }.flatMap(all::known) } }

    /**
     * @param isStory whether this is a run through the story. Then it is no other quest, unless the run has opened one
     * @return for one battle
     */
    fun finder(story: List<StoryBattle>, isStory: Boolean) =
        StoryFinder(story, parties.expected) { if (isStory) emptyList() else others }
}
