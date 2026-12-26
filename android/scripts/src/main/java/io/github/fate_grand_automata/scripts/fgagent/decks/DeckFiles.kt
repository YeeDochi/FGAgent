package io.github.fate_grand_automata.scripts.fgagent.decks

import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthNet

/** What is needed to choose parties. The model can be replaced without a new app. */
interface DeckFiles {
    val deckBook: DeckBook

    /** Every battle of the story, with all that its enemies can do to a party */
    val deckStories: DeckStories

    /** What ascensions and skills take */
    val growthCosts: GrowthCosts

    /** The caller has to close it. */
    fun openDeckNet(): DeckNet

    /** Trismegistus, for what to do between the battles. The caller has to close it too. */
    fun openGrowthNet(): GrowthNet
}
