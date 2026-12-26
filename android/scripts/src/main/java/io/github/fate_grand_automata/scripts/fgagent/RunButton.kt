package io.github.fate_grand_automata.scripts.fgagent

/** Our own button over the game, which pauses the run. */
interface RunButton {
    /** Whether it goes to the top of the screen, where it covers nothing of the lists of cards */
    var isAside: Boolean
}
