package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.ScreenChange
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.fate_grand_automata.scripts.models.FieldSlot

/** What a run would do next in a battle */
sealed interface RehearsedStep {
    /** @param number in the collection, 0 if nobody knows who it is */
    data class Who(val number: Int, val name: String)

    /** @param skill 0-based, like in all of these */
    data class Skill(val who: Who, val skill: Int, val target: Who?) : RehearsedStep
    data class MasterSkill(val skill: Int, val target: Who?) : RehearsedStep
    data class CommandSpell(val spell: AiAction.Spell, val target: Who) : RehearsedStep
    data class OrderChange(val leaves: Who, val enters: Who) : RehearsedStep

    /** @param slot of the enemy on the screen */
    data class Target(val slot: Int) : RehearsedStep
    data class Attack(val cards: List<Card>) : RehearsedStep

    /** @param who `null` if it can't be told */
    data class Card(val who: Who?, val type: CardTypeEnum, val isNp: Boolean)
}

/** Rules of the game, as `max_np` and `_add_np` in the simulator have them */
internal object NobleGauge {
    const val FULL = 100

    /** The game lifts 99% to 100%. */
    private const val ROUND_UP = 99

    /** In percent */
    fun most(npLevel: Int) = when (npLevel) {
        1 -> FULL
        in 2..4 -> 2 * FULL
        else -> 3 * FULL
    }

    fun filled(np: Double, most: Int): Int {
        val whole = np.coerceIn(0.0, most.toDouble()).toInt()

        return if (whole == ROUND_UP) FULL else whole
    }
}

/** The rest of the turn depends on what the game would show now. */
class RehearsalOverException : Exception()

/**
 * A battle in which everything is read from the [real] one, but nothing is done: [steps] has it instead.
 *
 * The screen does not change after a step, so what skills do to NP and stars is added to what is seen there. All else that
 * they change at once, like HP and the charge of enemies, is not known to the steps after them.
 */
class Rehearsal(private val real: BattleGame, private val plan: BattlePlan) : BattleGame by real {
    val steps: List<RehearsedStep> get() = done

    private val done = mutableListOf<RehearsedStep>()
    private var front = emptyList<Int?>()
    private var small: SeenHand? = null
    private var hand: SeenHand? = null

    /** What the screen shows, and what it would show by now. By slot, in percent */
    private var seenNp = emptyList<Int?>()
    private var gainedNp = List(FieldSlot.list.size) { 0 }
    private var gainedStars = 0

    override fun look(): BattleView {
        val view = real.look()
        val hud = view.hud
        seenNp = hud.allyNp

        return BattleView(
            hud.copy(
                allyNp = seenNp.zip(gainedNp) { seen, more -> seen?.plus(more) },
                stars = hud.stars?.let { (it + gainedStars).coerceAtLeast(0) },
            ),
            view.skills,
            // Nobody knows which cards the other ones would go to
            view.cardStars.takeIf { gainedStars == 0 }.orEmpty(),
            view.facts,
        )
    }

    /** One skill after the other, because what goes over the end of a gauge is lost. */
    override fun expect(change: ScreenChange) {
        gainedNp = gainedNp.mapIndexed { slot, before ->
            val seen = seenNp.getOrNull(slot)
            val member = front.getOrNull(slot)?.let(plan.members::getOrNull)
            if (seen == null || member == null || change.np[slot] == 0.0) {
                before
            } else {
                NobleGauge.filled(seen + before + change.np[slot], NobleGauge.most(member.npLevel)) - seen
            }
        }
        gainedStars += change.stars
    }

    override fun members() = real.members().also { front = it }

    override fun atk() = real.atk()

    override fun smallHand() = real.smallHand().also { small = it }

    override fun openCards() = real.openCards().let {
        if (gainedStars ==
            0
        ) {
            it
        } else {
            it.withoutStars()
        }
    }.also { hand = it }

    override fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean {
        done += RehearsedStep.Skill(inFront(slot), skill, target?.let(::inFront))

        return true
    }

    override fun useMasterSkill(skill: Int, target: Int?): Boolean {
        done += RehearsedStep.MasterSkill(skill, target?.let(::inFront))

        return true
    }

    override fun useCommandSpell(spell: AiAction.Spell, target: Int): Boolean {
        done += RehearsedStep.CommandSpell(spell, inFront(target))

        return true
    }

    /** Whoever comes has other HP, NP and cards. */
    override fun changeOrder(slot: Int, back: Int): Boolean {
        done += RehearsedStep.OrderChange(inFront(slot), who(FieldSlot.list.size + back))
        throw RehearsalOverException()
    }

    override fun pickTarget(slot: Int) {
        done += RehearsedStep.Target(slot)
    }

    override fun attack(cards: List<CommandCard>) {
        val seen = hand?.withOwnersFrom(small)
        done += RehearsedStep.Attack(
            cards.map { card ->
                when (card) {
                    is CommandCard.Face -> seen?.cards?.get(CommandCard.Face.list.indexOf(card)).let {
                        RehearsedStep.Card(it?.slot?.let(::inFront), it?.type ?: CardTypeEnum.Unknown, isNp = false)
                    }

                    is CommandCard.NP -> {
                        val slot = CommandCard.NP.list.indexOf(card)
                        RehearsedStep.Card(inFront(slot), CardTypeEnum.Unknown, isNp = true)
                    }
                }
            },
        )
        real.closeCards()
    }

    private fun inFront(slot: Int) = who(front.getOrNull(slot))

    private fun who(member: Int?): RehearsedStep.Who {
        val servant = member?.let(plan.members::getOrNull)?.servant

        return RehearsedStep.Who(servant?.collectionNo ?: 0, servant?.name ?: BattlePlan.UNKNOWN)
    }
}
