package io.github.fate_grand_automata.scripts.fgagent

/** The party that the party screen has shown in this run, with level, HP and ATK. Those are only good for this run. */
class PartyOfRun {
    var seen: BattleSetup? = null
        private set
    private var isSupportNew = false

    fun see(party: BattleSetup) {
        seen = party
        isSupportNew = false
    }

    /** Another support was chosen, and the party screen didn't come. Until it does, theirs are not known, in no battle. */
    fun onNewSupport() {
        isSupportNew = true
    }

    /** @param party [seen] as it stands in a battle. @param support their slot, `null` if they are not in front */
    fun known(party: BattleSetup, support: Int?) = if (isSupportNew) party.withoutNumbersOfSupport(support) else party
}
