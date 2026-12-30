package io.github.fate_grand_automata.scripts.ai.trismegistus

import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.DeckPlan
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRoster
import io.github.fate_grand_automata.scripts.ai.sheba.FRONT_SIZE
import io.github.fate_grand_automata.scripts.ai.sheba.StoryPlanner
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.AP_FOR_A_BATTLE
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.naturalLevelOf
import io.github.fate_grand_automata.scripts.fgagent.growth.withLevelsLeft
import kotlin.math.ceil
import kotlin.math.min

/** What [GrowthDecider] has to know. */
interface GrowthAdviser {
    /**
     * What Trismegistus says about this battle.
     *
     * @param mayUseMaterials without that it looks for another way than ascensions and skills
     * @param isUseful who may be raised, by collection number
     * @throws IllegalArgumentException if it can't say anything
     */
    fun advise(question: NextQuestion, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean): GrowthAdvice

    /**
     * Whether this servant would be in the front line of this battle, beside a friend.
     *
     * @param isRaised as strong as it can get, instead of as it is now
     */
    fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean): Boolean

    /** What a summon on these banners would be worth for this battle. Only those that would help */
    fun ratePickups(question: NextQuestion, banners: List<List<Int>>): Map<List<Int>, Double>

    /** Whether the battle was won, but took long */
    fun isSlow(question: NextQuestion): Boolean

    /** Whether the account can clear this quest without a friend */
    fun isEasy(question: NextQuestion, quest: FarmQuest): Boolean
}

/** Asks Trismegistus and Sheba. @param limit what the party of an account may cost, `null` if that isn't known */
class NetAdviser(
    private val nets: ModelFiles,
    private val files: AiFiles,
    private val decks: DeckFiles,
    private val limit: (Account) -> DeckLimit?,
) : GrowthAdviser {
    /** Of the battles on the screen. Those of [NextQuestion.battle] are cut in another way for some. */
    private val waves by lazy { files.storyBattles.associate { it.key to it.waves.size } }

    override fun advise(question: NextQuestion, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean) = plan {
        val facts = GrowthFacts(question.losses, mayUseMaterials = mayUseMaterials)

        advise(question.account, question.battle, facts, limit(question.account), isUseful)
    }

    override fun ratePickups(question: NextQuestion, banners: List<List<Int>>) =
        plan { ratePickups(question.account, question.battle, banners, limit(question.account)) }

    private fun <T> plan(ask: GrowthPlanner.() -> T) = nets.openDeckNet().use { net ->
        nets.openGrowthNet().use { GrowthPlanner(decks.deckBook, decks.growthCosts, net, it).ask() }
    }

    /** Together with friends like the last ones, and with everybody who was raised before and still waits for that */
    override fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean): Boolean {
        if (question.friends.isEmpty()) return true
        val natural = if (isRaised) decks.deckBook.naturalLevelOf(servant) else null
        val account = question.account.run { natural?.let { withLevelsLeft(servant, it) } ?: this }
        val roster = DeckRoster.of(account, decks.deckBook)
        val raised = account.raised + servant
        val now = if (question.wasLost) emptyList() else account.storyParty

        return try {
            nets.openDeckNet().use { net ->
                val planner = StoryPlanner(decks.deckBook, net)
                fun front(raised: Set<Int>) = planner
                    .plan(roster, question.battle, question.friends, limit(account), now, raised = raised)
                    .members.take(FRONT_SIZE - 1).map { it.servant }.filter { it in raised }
                val front = front(raised)

                servant in front && front.size > front(raised - servant).size
            }
        } catch (_: IllegalArgumentException) {
            // Then nobody knows
            true
        }
    }

    override fun isSlow(question: NextQuestion): Boolean {
        val key = question.battle.key

        return (question.wonIn ?: 0) > (waves[key] ?: question.battle.waves.size) * SLOW_WAVE
    }

    override fun isEasy(question: NextQuestion, quest: FarmQuest): Boolean {
        val battles = decks.sideQuests.battles(quest)

        return battles.isNotEmpty() && plan {
            battles.all {
                chance(question.account, decks.sideQuests.quest(it), limit(question.account)) >= DeckPlan.READY
            }
        }
    }

    private companion object {
        /** A battle with more turns than this for each wave takes long. */
        const val SLOW_WAVE = 3
    }
}

/**
 * What to do between two battles. Trismegistus sees the own servants without a friend. So it is only asked about
 * those who would fight beside one, as long as there are any.
 *
 * It doesn't know about summons either, so they only come when nothing else that is allowed would help: somebody new
 * may, and so may the embers among what is summoned.
 */
class GrowthDecider(private val adviser: GrowthAdviser) {
    /** Who was to be raised after a battle that was won. The next question shows what has become of it. */
    private var raised: Int? = null

    /**
     * Who was raised after a battle that was won, but is still too weak for the front line. Nobody else comes before
     * that is done.
     */
    private var unfinished: Int? = null

    /** What [GrowthAdviser.isEasy] said for these servants */
    private var easy = emptyList<OwnedServant>() to mutableMapOf<FarmQuest, Boolean>()

    fun next(question: NextQuestion) = Decision(question).answer()

    private inner class Decision(private val question: NextQuestion) {
        private val notes = mutableListOf<String>()

        fun answer() = question.banners?.let(::bestOf)
            ?: question.ahead?.let(::raiseFor)
            ?: if (question.wonIn == null) afterDefeat() else afterWin()

        private fun answer(step: NextStep, note: String = "") = NextAnswer(step, notes, note)

        private fun bestOf(banners: List<List<Int>>) = answer(
            adviser.ratePickups(question, banners).maxByOrNull { it.value }?.let { NextStep.Summon(it.key) }
                ?: NextStep.GiveUp(isForbidden = false),
        )

        /** Raises whoever helps now, and farms for the others. */
        private fun raiseFor(ahead: Ahead): NextAnswer {
            // Otherwise it would rather fight
            val lost = question.copy(losses = GrowthState.MAX_LOSSES)
            val advice = adviser.advise(lost, question.mayUseMaterials) { true }
            val note = "For ${question.battle.key}: ${advice.name}"
            if (advice.helps && advice.isAllowed) {
                if (advice.servant != null) return answer(advice.step, note)
                (advice.step as? NextStep.Farm)?.takeIf { it.kind in ahead.dailies }?.let { return answer(it, note) }
            }

            return advice.missing.firstNotNullOfOrNull { cost ->
                if (cost.items.isEmpty()) {
                    NextStep.Farm(DailyQuest.Kind.Qp, advice.farmLevel).takeIf { it.kind in ahead.dailies }
                        ?.let { answer(it, "Missing: ${cost.qp} QP") }
                } else {
                    collect(cost.items, ahead.quests)
                }
            } ?: answer(NextStep.Fight)
        }

        /** @param items all that is missing for one ascension or skill. Only if every one of them can be got here */
        private fun collect(items: Map<String, Int>, quests: List<FarmQuest>): NextAnswer? {
            val useful = quests.filter { quest -> items.keys.any { quest.gives(it) } }
                .sortedByDescending { it.value(items) }
            if (!items.keys.all { key -> useful.any { it.gives(key) && isEasy(it) } }) return null
            val quest = useful.first(::isEasy)
            val times = items.filterKeys { quest.gives(it) }.minOf { (key, need) -> need / quest.drops.getValue(key) }

            return answer(
                NextStep.Collect(quest, ceil(times).toInt().coerceIn(1, NextStep.Collect.MAX_TIMES)),
                "Missing: ${items.entries.joinToString { "${it.key} ${it.value}" }}. Farming ${quest.label}",
            )
        }

        private fun isEasy(quest: FarmQuest): Boolean {
            val servants = question.account.servants
            if (easy.first != servants) easy = servants to mutableMapOf()

            return easy.second.getOrPut(quest) { adviser.isEasy(question, quest) }
        }

        private fun afterDefeat(): NextAnswer {
            // The reserve fights as well in a battle that is hard, so if nobody is left for the front, anybody will do
            var isSomebodyLeftOut = false
            val first = askForFront { isSomebodyLeftOut = true }
            val advice = if (isSomebodyLeftOut && (first.servant == null || !first.helps || !first.isAllowed)) {
                ask(question.mayUseMaterials)
            } else {
                first
            }

            return when {
                advice.action == GrowthAction.Fight -> tryAgain(advice)
                advice.helps && advice.isAllowed -> answer(advice.step, "Before the next try: ${advice.name}")
                advice.state.win >= RETRY_WIN -> tryAgain(advice)
                question.summon != null -> answer(NextStep.Summon())
                else -> giveUp(advice)
            }
        }

        private fun tryAgain(advice: GrowthAdvice) =
            answer(NextStep.Fight, "Trying again: expected chance to win ${advice.state.percent}%")

        /** Says why it is no use to go on from here. */
        private fun giveUp(advice: GrowthAdvice): NextAnswer {
            // It was not asked about them
            val other = if (advice.helps || question.mayUseMaterials) advice else ask(mayUseMaterials = true)

            return if (other.helps && other.action != GrowthAction.Fight && !other.isAllowed) {
                answer(NextStep.GiveUp(true), "${other.name} would help, but the settings do not allow it")
            } else {
                answer(
                    NextStep.GiveUp(false),
                    "Nothing that can be done now helps much: expected chance to win ${other.state.percent}%",
                )
            }
        }

        private fun afterWin(): NextAnswer {
            raised?.let { servant -> unfinished = servant.takeUnless { wouldFight(it, isRaised = false) } }
            raised = null
            if (!question.mayRaise) return answer(NextStep.Fight)

            val advice = askForFront()
            val next = advice.toFinish()
                ?: advice.takeIf { it.servant != null && it.helps && it.isAllowed }
                ?: advice.takeIf { adviser.isSlow(question) }?.quicker()
            val percent = advice.state.percent
            raised = next?.servant

            return if (next == null) {
                answer(
                    NextStep.Fight,
                    "Nobody is raised now: Trismegistus says ${advice.name}, " +
                        "and without a friend the chance to win is $percent%",
                )
            } else {
                answer(
                    next.step,
                    "Before the next battle: ${next.name}. Without a friend the chance to win is $percent%",
                )
            }
        }

        private fun ask(mayUseMaterials: Boolean) = adviser.advise(question, mayUseMaterials) { true }

        /** Only for those who would fight in the front line. @param leftOut is called for each of the others */
        private fun askForFront(leftOut: () -> Unit = {}) = adviser.advise(question, question.mayUseMaterials) {
            wouldFight(it, isRaised = true).also { goes -> if (!goes) leftOut() }
        }

        private fun wouldFight(servant: Int, isRaised: Boolean): Boolean {
            val goes = adviser.wouldFight(question, servant, isRaised)
            if (!goes) {
                val since = if (isRaised) ", even if raised" else " yet"
                notes += "No.$servant would not be in the front line beside a friend$since"
            }

            return goes
        }

        /** The one of the party whose levels shorten a battle the most, for one that is won anyway */
        private fun GrowthAdvice.quicker() = state.candidates
            .filter { it.isInParty && it.canLevel && it.level < it.naturalLevel && it.levelStrength >= MIN_QUICKER }
            .sortedByDescending { it.levelStrength }
            .firstOrNull { wouldFight(it.servant, isRaised = true) }
            ?.let { levels(it) }

        private val GrowthAdvice.isAllowed get() = if (takesMaterials) question.mayUseMaterials else question.mayRaise
    }

    private fun GrowthAdvice.toFinish() =
        state.candidates.find { it.servant == unfinished && it.canLevel }?.let { levels(it) }

    private fun GrowthAdvice.levels(candidate: GrowthCandidate) = copy(
        action = GrowthAction.LevelUp,
        servant = candidate.servant,
        level = candidate.level,
        isAscension = false,
        gain = candidate.levelWin,
        helps = true,
        skill = null,
        classes = emptyList(),
    )

    private val GrowthAdvice.step
        get() = when (action) {
            GrowthAction.Fight -> NextStep.Fight
            GrowthAction.LevelUp -> if (isAscension) NextStep.Ascend(servant!!) else NextStep.RaiseLevel(servant!!)
            GrowthAction.SkillUp -> NextStep.RaiseSkill(servant!!, skill!!)
            GrowthAction.FarmEmbers -> NextStep.Farm(DailyQuest.Kind.Embers, farmLevel)
            GrowthAction.FarmQp -> NextStep.Farm(DailyQuest.Kind.Qp, farmLevel)
            GrowthAction.FarmMaterials -> NextStep.Farm(DailyQuest.Kind.Training, farmLevel, classes)
        }

    private val GrowthAdvice.takesMaterials
        get() = isAscension || action == GrowthAction.SkillUp || action == GrowthAction.FarmMaterials
    private val GrowthAdvice.name
        get() = listOfNotNull(
            action.key,
            servant?.let { "No.$it Lv.$level" },
            skill?.let { "skill $it" },
            "ascension".takeIf { isAscension },
        ).joinToString(" ")
    private val GrowthState.percent get() = (win * 100).toInt()

    private fun FarmQuest.gives(item: String) = (drops[item] ?: 0.0) >= MIN_DROP

    /** Which share of what is missing it brings, for its price */
    private fun FarmQuest.value(items: Map<String, Int>) =
        items.entries.sumOf { (key, need) -> min(drops[key] ?: 0.0, need.toDouble()) / need } / (ap + AP_FOR_A_BATTLE)

    private companion object {
        /** What comes less often than once in twenty clears is not farmed. */
        const val MIN_DROP = .05

        /** Sheba is too hopeful there, but the only other way is to give up. */
        const val RETRY_WIN = 0.5

        /** Of the strength. In a battle of three waves, that is 8 turns instead of 12. */
        const val MIN_QUICKER = .02
    }
}
