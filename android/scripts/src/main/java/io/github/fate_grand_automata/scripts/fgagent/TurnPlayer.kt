package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ActionMask56
import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AiDecision
import io.github.fate_grand_automata.scripts.ai.AiDecisionLoop
import io.github.fate_grand_automata.scripts.ai.PolicyInference
import io.github.fate_grand_automata.scripts.ai.PolicyResult
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.SimpleBuffTracker
import io.github.fate_grand_automata.scripts.models.CommandCard

/**
 * Plays the turns of one battle: looks at the [game], asks the model and does what it says.
 *
 * The model decides everything. This class only knows when to look, and what to do if something doesn't work. It does
 * the same as `BattleLoop` in `harness/loop.py` in FGAgent.
 */
class TurnPlayer(
    private val plan: BattlePlan,
    tables: ServantTables,
    policy: PolicyInference,
    private val game: BattleGame,
    story: List<StoryBattle> = emptyList(),
    private val log: (String) -> Unit = {},
) {
    private val memory = BattleMemory(plan, StoryFinder(story))
    private val buffs = SimpleBuffTracker()
    private val ai = AiDecisionLoop(tables, WatchedPolicy(policy), buffs)

    /** What is known about the hand of this turn */
    private var hand: SeenHand? = null

    val turn get() = memory.turn
    val maxTurns get() = plan.setup.maxTurns

    /** `null` if this is no battle of the main story, or if it isn't known which one */
    var storyBattle: StoryBattle? = null
        private set

    /** Turns in which the model could not pick the cards */
    var fallbackTurns = 0
        private set

    fun playTurn() {
        hand = null
        memory.beginTurn(game.look().hud.wave, game.isSameWave())
        memory.follow(game.members())

        useSkills()
        attack()
    }

    /** One action at a time, with a new look at the battle after each of them, until the model wants to attack. */
    private fun useSkills() {
        var isTargetPicked = false
        var refusals = 0

        while (refusals < MAX_REFUSALS) {
            see(game.look())
            val state = memory.state(hand ?: peek()).copy(targetSwitched = isTargetPicked)
            log(state.toText())
            forgetFallenEnemies(state)
            val decision = try {
                ai.decide(buffs.addTo(state))
            } catch (e: PolicyException) {
                log("No skills: $e")
                return
            }

            val action = decision.action
            val isDone = when (action) {
                // They are decided once the card screen is open
                is AiAction.CommandCard, is AiAction.NoblePhantasm -> return

                is AiAction.ServantSkill -> use(action, decision)

                is AiAction.MasterSkill -> use(action, decision)

                is AiAction.OrderChange -> use(action, decision)

                is AiAction.SetTarget -> use(action, decision).also { isTargetPicked = true }
            }
            if (isDone) {
                buffs.onUsed(action, state, choiceFor(action))
            } else {
                refusals++
            }
        }
        log("Too much was refused, so on to the cards")
    }

    private fun see(view: BattleView) {
        val before = memory.found
        memory.see(view)

        val found = memory.found
        if (found != null && found !== before) {
            log("Story battle: $found")
            storyBattle = found.battles.singleOrNull() ?: storyBattle?.takeIf { it in found.battles }
        }
    }

    /** Buffs of an enemy go away when [buffs] sees it fallen, but others are in its place before anybody looks again. */
    private fun forgetFallenEnemies(state: AiBattleState) {
        val new = memory.newEnemies()
        if (new.isEmpty()) return

        buffs.addTo(
            state.copy(
                enemies = state.enemies.mapIndexed { i, enemy ->
                    if (i in
                        new
                    ) {
                        enemy?.copy(hp = 0)
                    } else {
                        enemy
                    }
                },
            ),
        )
    }

    /** Which option of the skill was picked, if it has some */
    private fun choiceFor(action: AiAction) = (action as? AiAction.ServantSkill)
        ?.let { memory.memberAt(it.servantIdx)?.choices?.get(it.skillIdx)?.option } ?: 0

    /**
     * The hand before any skill is used. Without it, the model would plan for the wrong cards.
     *
     * It stays the same for the whole turn, except for who the cards belong to after an Order Change.
     */
    private fun peek(): SeenHand {
        val seen = game.smallHand() ?: game.openCards().also { game.closeCards() }
        log("Hand: $seen")
        hand = seen

        return seen
    }

    /** @return `false` if the game didn't let us */
    private fun use(action: AiAction.ServantSkill, decision: AiDecision): Boolean {
        val member = memory.memberAt(action.servantIdx) ?: return false
        val target = action.allyTargetIdx.takeIf { decision.asksForAlly }
        log("$member: skill ${action.skillIdx + 1}${target.toText()} ${decision.toText()}")

        val isUsed = game.useSkill(action.servantIdx, action.skillIdx, target, member.choices[action.skillIdx])
        memory.skillUsed(action.servantIdx, action.skillIdx, isRefused = !isUsed)
        if (!isUsed) log("The game refused the skill")

        return isUsed
    }

    private fun use(action: AiAction.MasterSkill, decision: AiDecision): Boolean {
        val target = action.allyTargetIdx.takeIf { decision.asksForAlly }
        log("Master skill ${action.skillIdx + 1}${target.toText()} ${decision.toText()}")

        if (!game.useMasterSkill(action.skillIdx, target)) return masterSkillFailed()
        memory.masterSkillUsed(action.skillIdx)

        return true
    }

    private fun use(action: AiAction.OrderChange, decision: AiDecision): Boolean {
        log("Order Change: ${memory.memberAt(action.frontIdx)} with reserve ${action.backIdx + 1} ${decision.toText()}")

        if (!game.changeOrder(action.frontIdx, action.backIdx)) return masterSkillFailed()
        memory.masterSkillUsed(ORDER_CHANGE_SKILL)
        memory.orderChanged(action.frontIdx, action.backIdx)
        memory.follow(game.members())
        hand = null

        return true
    }

    private fun use(action: AiAction.SetTarget, decision: AiDecision): Boolean {
        log("Target: enemy ${action.enemyIdx + 1} ${decision.toText()}")
        game.pickTarget(memory.slotOfEnemy(action.enemyIdx))
        memory.targetPicked(action.enemyIdx)

        return true
    }

    private fun masterSkillFailed(): Boolean {
        log("It had no effect. This quest may have its own Mystic Code, so master skills are off for this battle")
        memory.turnOffMasterSkills()

        return false
    }

    /** The cards are decided once the real hand is on the screen: a skill may have changed it, or it was misread. */
    private fun attack() {
        val real = game.openCards().withOwnersFrom(hand)
        val nps = game.readyNps()
        log("Cards: $real, NPs: $nps")

        val cards = try {
            if (!real.isComplete) throw PolicyException("Not all cards were recognized")
            decideCards(real, nps)
        } catch (e: PolicyException) {
            log("Cards by priority: $e")
            fallbackTurns++
            real.byPriority(nps)
        }
        log("Attack: ${cards.joinToString(" ") { if (it is CommandCard.NP) "NP $it" else "$it" }}")

        game.attack(cards)

        val state = memory.state(real)
        for (card in cards) buffs.onUsed(card.toAction(), state)
        buffs.onTurnEnd()
    }

    private fun CommandCard.toAction() = when (this) {
        is CommandCard.Face -> AiAction.CommandCard(CommandCard.Face.list.indexOf(this))
        is CommandCard.NP -> AiAction.NoblePhantasm(CommandCard.NP.list.indexOf(this))
    }

    private fun decideCards(hand: SeenHand, nps: Set<CommandCard.NP>): List<CommandCard> {
        val state = buffs.addTo(memory.state(hand).withReadyNps(nps))
        val noSkills = BooleanArray(ActionMask56.SIZE) { it < ActionMask56.CARDS }

        return buildList {
            while (size < SeenHand.CARDS_PER_TURN) {
                val card = when (val action = ai.decide(state.copy(selected = toList()), noSkills).action) {
                    is AiAction.CommandCard -> CommandCard.Face.list[action.handIdx]
                    is AiAction.NoblePhantasm -> CommandCard.NP.list[action.servantIdx]
                    else -> null
                }
                // Without any legal action the model gets the first card, again and again
                if (card == null || card in this) throw PolicyException("The model found no card to play")
                add(card)
            }
        }
    }

    /** An NP card on the screen is ready, whatever was read before. */
    private fun AiBattleState.withReadyNps(nps: Set<CommandCard.NP>) = copy(
        front = front.zip(CommandCard.NP.list) { ally, np ->
            if (np in nps && ally != null && ally.np < FULL_NP) ally.copy(np = FULL_NP) else ally
        },
    )

    private fun AiBattleState.toText() = buildString {
        append("Turn $turn, wave $wave/$waves")
        for ((i, ally) in front.withIndex()) {
            append(" | ")
            if (ally ==
                null
            ) {
                append("-")
            } else {
                append("${memory.memberAt(i)} ${ally.hp} NP${ally.np.toInt()} ${ally.cooldowns}")
            }
        }
        append(" | Master $masterCooldowns")
        for ((i, enemy) in enemies.withIndex()) {
            append(if (i == target) " | *" else " | ")
            append(enemy?.run { "$className $hp/$maxHp $charge/$maxCharge" } ?: "-")
        }
    }

    private fun Int?.toText() = if (this == null) "" else " on ${memory.memberAt(this)}"

    private fun AiDecision.toText() = "(%.0f%%, %.0f ms)".format(confidence * 100, latencyMs)

    /** Tells errors of the model from those of everything else. A battle can go on without the model. */
    private class WatchedPolicy(private val policy: PolicyInference) : PolicyInference {
        override val obsSize get() = policy.obsSize

        override fun selectAction(obs338: FloatArray, mask56: BooleanArray): PolicyResult = try {
            policy.selectAction(obs338, mask56)
        } catch (e: Exception) {
            throw PolicyException("The model failed", e)
        }
    }

    private class PolicyException(message: String, cause: Exception? = null) : Exception(message, cause) {
        override fun toString() = listOfNotNull(message, cause).joinToString(": ")
    }

    private companion object {
        const val MAX_REFUSALS = 3
        const val ORDER_CHANGE_SKILL = 2
        const val FULL_NP = 100.0
    }
}
