package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind

/**
 * What the player allows after a lost battle.
 *
 * @param maxDefeats how many lost tries of one battle to go on from. 0 = none
 * @param mayRaise whether embers and QP may be used for levels. Without that nothing is farmed for it either
 * @param mayUseMaterials the same for ascensions and skills
 * @param summons what else may be used, in this order, if nobody can be raised
 */
data class ComebackRules(
    val maxDefeats: Int,
    val mayRaise: Boolean,
    val mayUseMaterials: Boolean = false,
    val summons: List<SummonKind> = emptyList(),
)

/** What [Comeback] needs of the game. Every step ends where the next one can start. */
interface ComebackGame :
    SummonGame,
    RaiseGame {
    /** Leaves the lost battle. Its AP is gone, and nothing else is taken. */
    fun withdraw()

    /**
     * Asks a model what to do next, see [NextQuestion]. What it says has passed the checks of the contract.
     *
     * @throws NoAnswerException if there is no valid answer
     */
    fun ask(
        battle: String,
        wonIn: Int?,
        losses: Int,
        mayRaise: Boolean,
        mayUseMaterials: Boolean,
        summon: SummonKind?,
        banners: List<List<Int>>?,
    ): NextAnswer

    /** To where the story goes on */
    fun toStory()

    override fun log(text: String)
}

/**
 * Goes on with the story after a lost battle: withdraws, asks a model what to do, and raises or farms until it says to
 * fight. The party model then chooses the friend and the party anew, so a servant who was raised can take part.
 *
 * It never revives the party, see [Revivals].
 *
 * The daily quests are played by the script, like every battle. So [prepare] can end with one of them open, and has to be
 * called again when that battle is over.
 */
class Comeback(private val rules: ComebackRules, private val game: ComebackGame) {
    /** Why it does not try again */
    enum class End {
        /** The screen of the defeat stays for the player. */
        Stays,

        /** Nothing that can be done now makes the battle easy enough. */
        TooHard,

        /** Raising somebody would help, but the player has not allowed it. */
        NotAllowed,

        /** It was tried, but nothing has changed. */
        RaiseFailed,
        NoDailyQuest,
    }

    private val raiser = Raiser(game)
    private val summoning = Summoning(rules.summons, game)

    /** Whether raising has not worked before a defeat. The rest of the run goes on without it, as it is won anyway. */
    private var isStopped = false

    /** Lost tries of each battle */
    private val tries = mutableMapOf<String, Int>()

    /** Defeats since somebody was raised, also those after which the party was revived */
    private val losses = mutableMapOf<String, Int>()

    /** The same, but nothing takes them away */
    private val allLosses = mutableMapOf<String, Int>()

    /** What all of this is for. `null` while the story goes on */
    private var battle: String? = null

    /** What is being played instead of the story */
    private var farm: DailyQuest? = null

    /** How many of [summons] and [quartzSummons] the account knows of */
    private var summonsRead = 0

    /** Servants raised and quests farmed since the defeat */
    private var steps = 0

    /** Daily quests are only played below this level, because this one was lost. */
    private var tooHard = Int.MAX_VALUE

    val isUnderway get() = battle != null

    /** For the report */
    var defeats = 0
        private set
    var farmed = 0
        private set
    val raised: List<Int> get() = raiser.raised

    /** How many times ten with Friend Points, and [quartzSummons] = how many times eleven with Saint Quartz */
    val summons get() = summoning.tens
    val quartzSummons get() = summoning.elevens

    /** Defeats in this battle since somebody was raised */
    fun lossesOf(battle: String) = losses[battle] ?: 0

    /** All defeats in this battle */
    fun defeatsOf(battle: String) = allLosses[battle] ?: 0

    /** What could be summoned next for this battle, if the player allows any of it */
    fun nextSummon(battle: String) = summoning.next(battle)

    /** It was lost, but goes on. So that was no try of its own. */
    fun onRevived(battle: String) {
        defeats++
        count(battle)
    }

    private fun count(lost: String) {
        losses[lost] = lossesOf(lost) + 1
        allLosses[lost] = defeatsOf(lost) + 1
    }

    /**
     * After a defeat, while its screen is still there.
     *
     * @param lost the battle of the story, `null` if it isn't known or can't be won by raising somebody
     */
    fun onDefeat(lost: String?): End? {
        farm?.let {
            game.log("The daily quest of level ${it.level} was lost")
            tooHard = it.level!!
            farm = null
            game.withdraw()
            return null
        }

        defeats++
        if (lost == null) return End.Stays
        val tried = tries[lost] ?: 0
        if (tried >= rules.maxDefeats) {
            game.log("Lost $lost, and that is enough: $tried of ${rules.maxDefeats} tries were used")
            return End.Stays
        }
        tries[lost] = tried + 1
        count(lost)
        game.log("Lost $lost, try ${tried + 1} of ${rules.maxDefeats}")
        // Not before it is clear that this leads on: afterwards the player can't revive the party any more
        val answer = plan(lost)
        (answer.step as? NextStep.GiveUp)?.let {
            logStep(answer)
            return stop(it)
        }
        game.withdraw()
        battle = lost
        steps = 0

        return null
    }

    /**
     * The daily quest that was opened has not begun, and the game is back in the menus: after an apple was eaten for it, or because the
     * game went to its title. So [prepare] has to open it again. That is no further step.
     */
    fun onNotBegun() {
        if (farm == null) return
        farm = null
        steps--
    }

    /**
     * Gets ready for the next try, from a screen of the menus. Afterwards either the story goes on, or a daily quest is open.
     */
    fun prepare(): End? {
        val battle = battle ?: return null
        readSummoned(battle)
        farm?.let(::onFarmed)
        while (steps < MAX_STEPS) {
            steps++
            val answer = plan(battle)
            logStep(answer)
            when (val step = answer.step) {
                NextStep.Fight -> return fight()
                is NextStep.GiveUp -> return stop(step)
                is NextStep.Summon -> summon(battle)
                is NextStep.Farm -> return open(step)
                else -> raise(battle, step)?.let { return it }
            }
        }
        game.log("$MAX_STEPS steps have not been enough for this battle")

        return End.TooHard
    }

    /**
     * After a battle that was won, from a screen of the menus: raises those who need it for battles like that one. A strong friend can
     * win for weak servants, so without this nobody would be raised before the first defeat, and battles would take longer and longer.
     *
     * Only what is there already is used: nothing is farmed or summoned.
     *
     * @param turns how many it took
     */
    fun grow(won: String, turns: Int) {
        if (isUnderway || isStopped || !rules.mayRaise) return
        for (raises in 0..MAX_RAISES) {
            if (raises == MAX_RAISES) {
                showLastRaise(won, turns)
                break
            }
            val answer = ask(won, rules.mayRaise, rules.mayUseMaterials, wonIn = turns)
            logStep(answer)
            if (answer.step == NextStep.Fight) break
            if (raise(won, answer.step) != null) {
                stopGrowing()
                break
            }
        }
        game.toStory()
    }

    /**
     * Nothing is allowed any more. It is only asked so the model sees what became of the last one, and the story goes on
     * without an answer too.
     */
    private fun showLastRaise(won: String, turns: Int) {
        try {
            logStep(ask(won, mayRaise = false, mayUseMaterials = false, wonIn = turns))
        } catch (e: NoAnswerException) {
            game.log("Nobody else is raised now: ${e.message}")
        }
    }

    /** Nobody is raised any more before a defeat. */
    fun stopGrowing() {
        isStopped = true
        game.log("Raising did not work, so this run goes on without it until a battle is lost")
    }

    private fun plan(battle: String) =
        ask(battle, rules.mayRaise, rules.mayUseMaterials, summon = summoning.next(battle))

    private fun ask(
        battle: String,
        mayRaise: Boolean,
        mayUseMaterials: Boolean,
        wonIn: Int? = null,
        summon: SummonKind? = null,
        banners: List<List<Int>>? = null,
    ) = game.ask(battle, wonIn, losses[battle] ?: 0, mayRaise, mayUseMaterials, summon, banners)
        .also { it.notes.forEach(game::log) }

    private fun logStep(answer: NextAnswer) {
        if (answer.note.isNotEmpty()) game.log(answer.note)
    }

    private fun stop(step: NextStep.GiveUp) = if (step.isForbidden) End.NotAllowed else End.TooHard

    private fun fight(): End? {
        battle = null
        game.toStory()

        return null
    }

    private fun summon(battle: String) {
        val kind = checkNotNull(summoning.next(battle)) { "Nothing may be summoned" }
        summoning.summon(kind, battle) { banners ->
            // Any other step means that none of them is worth it
            val answer = ask(battle, rules.mayRaise, rules.mayUseMaterials, summon = kind, banners = banners)

            (answer.step as? NextStep.Summon)?.also { logStep(answer) }?.banner
        }
        readSummoned(battle)
    }

    /**
     * Who comes can be raised, or be in the party of the next try. The game may go to its title after a summon was paid, or while
     * this reads. Then [prepare] does it before anybody is asked again.
     */
    private fun readSummoned(battle: String) {
        val paid = summons + quartzSummons
        if (paid == summonsRead) return
        game.readChanges()
        game.readEmbers()
        losses[battle] = 0
        summonsRead = paid
    }

    private fun raise(battle: String, step: NextStep): End? {
        when (raiser.raise(step)) {
            Raiser.Result.Raised -> losses[battle] = 0
            Raiser.Result.Outdated -> Unit
            Raiser.Result.Failed -> return End.RaiseFailed
        }

        return null
    }

    private fun open(step: NextStep.Farm): End? {
        val level = DailyQuest.LEVELS.lastOrNull { it <= step.maxLevel && it < tooHard } ?: return End.TooHard
        farm = game.openDaily(step.kind, level, step.classes) ?: return End.NoDailyQuest
        game.log("Daily quest: ${step.kind.name} Lv.${farm?.level}")

        return null
    }

    /** Nobody sees the end of every battle, so all count that were not lost. */
    private fun onFarmed(quest: DailyQuest) {
        farm = null
        farmed++
        if (quest.kind == DailyQuest.Kind.Embers) game.readEmbers() else game.readItems()
    }

    private companion object {
        const val MAX_STEPS = 12

        /** Between two battles that are won. Each takes about a minute, and there is another chance after the next one. */
        const val MAX_RAISES = 3
    }
}
