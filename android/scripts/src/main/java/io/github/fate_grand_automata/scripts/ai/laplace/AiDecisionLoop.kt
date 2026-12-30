package io.github.fate_grand_automata.scripts.ai.laplace

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.SimpleBuffTracker
import io.github.fate_grand_automata.scripts.ai.asksForAlly
import io.github.fate_grand_automata.scripts.models.CommandCard

/** What [AiDecisionLoop] needs from the game. */
interface BattleControls {
    /**
     * The battle as it is now. Only called while no card is picked yet.
     *
     * Servants only have their [startingBuffs] in it. [AiBattleState.selected] and [AiBattleState.targetSwitched] don't
     * have to be filled in.
     */
    fun read(): AiBattleState

    /** Returns as soon as the battle can be read again. The third card or NP of a turn starts the attack. */
    fun perform(decision: AiDecision)
}

data class AiDecision(
    val action: AiAction,
    val confidence: Float,
    val latencyMs: Double,
    /** Whether the game will ask which ally the skill is for */
    val asksForAlly: Boolean,
)

/**
 * Plays like the model did in training: one action at a time, and a new look at the battle after each of them.
 *
 * Make a new one for every battle, because of what [buffs] remembers.
 */
class AiDecisionLoop(
    tables: ServantTables,
    policy: PolicyInference,
    private val buffs: SimpleBuffTracker = SimpleBuffTracker(),
) {
    private val decider = AiBattleDecider(tables, policy)

    /** Everything up to the third card or NP. Returns what was done, which is nothing if the battle is already over. */
    fun playTurn(battle: BattleControls): List<AiDecision> {
        val decisions = mutableListOf<AiDecision>()
        val selected = mutableListOf<CommandCard>()
        val used = BooleanArray(ActionMask56.SIZE)
        var targetSwitched = false
        var state = battle.read()

        while (!state.isOver) {
            val decision = decide(
                buffs.addTo(state).copy(selected = selected.toList(), targetSwitched = targetSwitched),
                used,
            )
            battle.perform(decision)
            decisions += decision

            val action = decision.action
            buffs.onUsed(action, state)
            markUsed(used, action)
            when (action) {
                is AiAction.SetTarget -> targetSwitched = true

                is AiAction.CommandCard -> selected += CommandCard.Face.list[action.handIdx]

                is AiAction.NoblePhantasm -> selected += CommandCard.NP.list[action.servantIdx]

                is AiAction.ServantSkill, is AiAction.MasterSkill, is AiAction.OrderChange,
                is AiAction.CommandSpell,
                -> {}
            }

            if (selected.size == CARDS_PER_TURN) {
                buffs.onTurnEnd()
                break
            }
            // The cards cover everything that could be read
            if (selected.isEmpty()) state = battle.read()
        }

        return decisions
    }

    /**
     * Only asks the model, without remembering anything.
     *
     * @param state including all buffs
     * @param used actions that are not to be picked, even if they look legal
     */
    fun decide(state: AiBattleState, used: BooleanArray = BooleanArray(ActionMask56.SIZE)): AiDecision {
        val first = decider.choose(state, used)
        val isChange = ActionMask56.decode(first.action) is AiAction.OrderChange
        val result = if (isChange) decider.orderChange(state, first) else first
        val action = ActionMask56.decode(result.action)

        return AiDecision(action, result.confidence, result.latencyMs, state.asksForAlly(action))
    }

    /**
     * No skill can be used twice in a turn. If a cooldown was misread or a tap got lost, the model would otherwise see
     * the same battle again and pick the same skill forever.
     */
    private fun markUsed(used: BooleanArray, action: AiAction) {
        when (action) {
            is AiAction.ServantSkill -> action.copy(allyTargetIdx = 0).index.let { used.fill(true, it, it + 3) }

            is AiAction.MasterSkill -> action.copy(allyTargetIdx = 0).index.let { used.fill(true, it, it + 3) }

            is AiAction.OrderChange -> {
                used.fill(true, ActionMask56.ORDER_CHANGES, ActionMask56.TARGETS)
                // Somebody else with their own skills stands there now
                AiAction.ServantSkill(action.frontIdx, 0, 0).index.let { used.fill(false, it, it + 9) }
            }

            is AiAction.CommandSpell, is AiAction.SetTarget, is AiAction.CommandCard, is AiAction.NoblePhantasm -> {}
        }
    }

    private companion object {
        const val CARDS_PER_TURN = 3
    }
}
