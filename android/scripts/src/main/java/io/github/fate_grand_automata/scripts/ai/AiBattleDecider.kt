package io.github.fate_grand_automata.scripts.ai

/**
 * The model as a function from a battle to its next action, for those who bring their own loop. [AiDecisionLoop] is one
 * that is ready to use.
 *
 * Remembers nothing: the same battle always gets the same answer. So a skill that was used has to be on cooldown in the
 * next state, even if the screen can't be read, or it is picked again.
 */
class AiBattleDecider(tables: ServantTables, private val policy: PolicyInference) {
    private val inputs338 = ObsBuilder338(tables)
    private val inputs1611 = ObsBuilder1611(tables)

    /**
     * @param state including the buffs from skills, see [SimpleBuffTracker.addTo], and the cards that were already
     * picked this turn. The battle must not be over.
     * @return number of a legal action, 0 to 55. [AiAction.decode] tells what it is.
     */
    fun next(state: AiBattleState): Int = choose(state).action

    /** @param excluded actions that are not to be picked, even if they look legal */
    internal fun choose(state: AiBattleState, excluded: BooleanArray? = null): PolicyResult {
        val legal = ActionMask56.build(state)
        val mask = if (excluded == null) legal else BooleanArray(legal.size) { legal[it] && !excluded[it] }
        val obs = if (policy.obsSize == ObsBuilder1611.SIZE) inputs1611.build(state) else inputs338.build(state)

        return policy.selectAction(obs, mask)
    }
}
