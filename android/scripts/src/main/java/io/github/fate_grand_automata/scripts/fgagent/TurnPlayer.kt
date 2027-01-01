package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.SimpleBuffTracker
import io.github.fate_grand_automata.scripts.ai.asksForAlly
import io.github.fate_grand_automata.scripts.ai.legalActions
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.models.CommandCard

/**
 * Plays the turns of one battle: looks at the [game], asks the model and does what it says.
 *
 * @param isGimmick if the player says so. Battles of the [story] are known.
 *
 * The model decides everything. This class only knows when to look, and what to do if something doesn't work.
 */
class TurnPlayer(
    private val plan: BattlePlan,
    private val models: CheckedModels,
    private val game: BattleGame,
    finder: StoryFinder = StoryFinder(emptyList()),
    private val isGimmick: Boolean = false,
    private val log: (String) -> Unit = {},
) {
    private val memory = BattleMemory(plan, finder)
    private val buffs = SimpleBuffTracker()
    private val watch =
        BuffWatch(game, buffs, { isGimmick || storyBattle?.isGimmick == true }, memory::castsOn, log)

    /** What is known about the hand of this turn */
    private var hand: SeenHand? = null

    /** Of the whole battle, also if it was begun by somebody else */
    val turn get() = memory.turn

    /** Of these, those that were played here */
    var played = 0
        private set
    val maxTurns get() = plan.setup.maxTurns

    /** `null` if this is no battle of the main story, or if it isn't known which one */
    var storyBattle: StoryBattle? = null
        private set

    /** Turns in which the model could not pick the cards */
    var fallbackTurns = 0
        private set

    /** The battle as it was when the model was asked the last time */
    var lastState: AiBattleState? = null
        private set

    /** The party was revived, see [BattleMemory.goesOnFrom]. Their buffs are gone, and those of the enemies are read again. */
    fun goesOnFrom(before: TurnPlayer) {
        memory.goesOnFrom(before.memory)
        storyBattle = before.storyBattle
    }

    fun playTurn() {
        hand = null
        played++
        memory.beginTurn(game.look().hud.wave, game.isSameWave())
        follow()

        useSkills()
        attack()
    }

    private fun follow() {
        memory.follow(game.members())
        memory.knowAtk(game.atk())
    }

    /** One action at a time, with a new look at the battle after each of them, until the model wants to attack. */
    private fun useSkills() {
        var isTargetPicked = false
        var refusals = 0
        var areBuffsKnown = false

        while (refusals < MAX_REFUSALS) {
            see(game.look())
            val state = memory.state(hand ?: peek()).copy(targetSwitched = isTargetPicked)
            forgetFallenEnemies(state)
            if (!areBuffsKnown) watch.turnBegins(state, memory::slotOfEnemy)
            areBuffsKnown = true
            val withBuffs = buffs.addTo(state)
            lastState = withBuffs
            log(withBuffs.toText())
            val legal = withBuffs.legalActions()
            if (legal.isEmpty()) return
            val answer = try {
                models.act(withBuffs, legal)
            } catch (e: NoAnswerException) {
                log("No skills: ${e.message}")
                return
            }

            val action = answer.action
            val asksForAlly = state.asksForAlly(action)
            val isDone = when (action) {
                // They are decided once the card screen is open
                is AiAction.CommandCard, is AiAction.NoblePhantasm -> return

                is AiAction.ServantSkill -> use(action, asksForAlly, answer.note)

                is AiAction.MasterSkill -> use(action, asksForAlly, answer.note)

                is AiAction.OrderChange -> use(action, answer.note)

                is AiAction.CommandSpell -> use(action, answer.note)

                is AiAction.SetTarget -> use(action, answer.note).also { isTargetPicked = true }
            }
            if (isDone) {
                game.expect(buffs.shownAtOnce(action, state, choiceFor(action)))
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
            val isStory = found.battles.all { it.isStory }
            val what = when {
                found.isLikely -> "Enemies like those of"
                isStory -> "Story battle:"
                else -> "Known battle:"
            }
            log("$what $found")
            if (isStory && !found.isLikely) {
                storyBattle = found.battles.singleOrNull() ?: storyBattle?.takeIf { it in found.battles }
            }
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
        val seen = game.smallHand() ?: game.openCards().also { game.closeCards() }.withoutStars()
        log("Hand: $seen")
        hand = seen

        return seen
    }

    /** @return `false` if the game didn't let us */
    private fun use(action: AiAction.ServantSkill, asksForAlly: Boolean, note: String): Boolean {
        val member = memory.memberAt(action.servantIdx) ?: return false
        val target = action.allyTargetIdx.takeIf { asksForAlly }
        log("$member: skill ${action.skillIdx + 1}${target.toText()} $note")

        val isUsed = game.useSkill(action.servantIdx, action.skillIdx, target, member.choices[action.skillIdx])
        memory.skillUsed(action.servantIdx, action.skillIdx, isRefused = !isUsed)
        if (!isUsed) log("The game refused the skill")

        return isUsed
    }

    private fun use(action: AiAction.MasterSkill, asksForAlly: Boolean, note: String): Boolean {
        val target = action.allyTargetIdx.takeIf { asksForAlly }
        log("Master skill ${action.skillIdx + 1}${target.toText()} $note")

        if (!game.useMasterSkill(action.skillIdx, target)) return masterSkillFailed()
        memory.masterSkillUsed(action.skillIdx)

        return true
    }

    private fun use(action: AiAction.OrderChange, note: String): Boolean {
        log("Order Change: ${memory.memberAt(action.frontIdx)} with reserve ${action.backIdx + 1} $note")

        if (!game.changeOrder(action.frontIdx, action.backIdx)) return masterSkillFailed()
        memory.masterSkillUsed(ORDER_CHANGE_SKILL)
        memory.orderChanged(action.frontIdx, action.backIdx)
        follow()
        hand = null

        return true
    }

    private fun use(action: AiAction.CommandSpell, note: String): Boolean {
        log("Command Spell: ${action.spell}${action.allyIdx.toText()} $note")

        if (!game.useCommandSpell(action.spell, action.allyIdx)) {
            log("It had no effect, so Command Spells are off for this battle")
            memory.turnOffCommandSpells()
            return false
        }
        memory.commandSpellUsed()

        return true
    }

    private fun use(action: AiAction.SetTarget, note: String): Boolean {
        log("Target: enemy ${action.enemyIdx + 1} $note")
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
        watch.turnEnds(memory.state(hand ?: peek()), memory::slotOfEnemy)
        val real = game.openCards().withOwnersFrom(hand)
        val nps = game.readyNps()
        log("Cards: $real, NPs: $nps")

        val cards = decideCards(real, nps)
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
        if (!hand.isComplete) return byPriority(hand, nps, "Not all cards were recognized")
        val state = buffs.addTo(memory.state(hand).withReadyNps(nps))

        return buildList {
            while (size < SeenHand.CARDS_PER_TURN) {
                val now = state.copy(selected = toList())
                val legal = now.legalActions().filter { it is AiAction.CommandCard || it is AiAction.NoblePhantasm }
                if (legal.isEmpty()) return byPriority(hand, nps, "The model found no card to play")
                val action = try {
                    models.act(now, legal).action
                } catch (e: NoAnswerException) {
                    return byPriority(hand, nps, e.message)
                }
                add((CommandCard.Face.list + CommandCard.NP.list).first { it.toAction() == action })
            }
        }
    }

    private fun byPriority(hand: SeenHand, nps: Set<CommandCard.NP>, reason: String?): List<CommandCard> {
        log("Cards by priority: $reason")
        fallbackTurns++

        return hand.byPriority(nps)
    }

    /** An NP card on the screen is ready, whatever was read before. */
    private fun AiBattleState.withReadyNps(nps: Set<CommandCard.NP>) = copy(
        front = front.zip(CommandCard.NP.list) { ally, np ->
            if (np in nps && ally != null && ally.np < FULL_NP) ally.copy(np = FULL_NP) else ally
        },
    )

    private fun AiBattleState.toText() = buildString {
        append("Turn $turn, wave $wave/$waves, $enemiesLeft enemies left, $commandSpells Command Spells")
        for ((i, ally) in front.withIndex()) {
            append(" | ")
            if (ally ==
                null
            ) {
                append("-")
            } else {
                append("${memory.memberAt(i)} Lv${ally.level} ${ally.hp} NP${ally.np.toInt()} ${ally.cooldowns}")
            }
        }
        append(" | Master $masterCooldowns")
        for ((i, enemy) in enemies.withIndex()) {
            append(if (i == target) " | *" else " | ")
            append(enemy?.run { "$className Lv$level $hp/$maxHp $charge/$maxCharge" } ?: "-")
            enemy?.buffs?.map { it.kind }?.distinct()?.forEach { append(" $it") }
        }
    }

    private fun Int?.toText() = if (this == null) "" else " on ${memory.memberAt(this)}"

    private companion object {
        const val MAX_REFUSALS = 3
        const val ORDER_CHANGE_SKILL = 2
        const val FULL_NP = 100.0
    }
}
