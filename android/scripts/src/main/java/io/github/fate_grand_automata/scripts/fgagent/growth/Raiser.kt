package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest

/** What it takes to raise servants in the game. Every step ends where the next one can start. */
interface RaiseGame {
    /** Of the best card of this servant, as far as is known */
    fun level(servant: Int): Int

    /**
     * Uses embers and QP, and reads what has changed of the account.
     *
     * @return `false` if there is no such card in the game, or it does not raise it now. Nothing was used then
     */
    fun raise(servant: Int, level: Int): Boolean

    /** One level of a skill, from 1. @return `false` if the game doesn't offer it at the known price. Nothing was used then */
    fun raiseSkill(servant: Int, level: Int, skill: Int): Boolean

    /** @return like that of [raiseSkill] */
    fun ascend(servant: Int, level: Int): Boolean

    /** Reads servants that are new or were raised. */
    fun readChanges()

    /** Counts the embers. They are cards in the list of servants. */
    fun readEmbers()

    /** Reads QP and all items. */
    fun readItems()

    /**
     * Opens the hardest daily quest up to this level, up to the choice of a support.
     *
     * @param classes of training grounds, the best first
     * @return `null` if there is none today
     */
    fun openDaily(kind: DailyQuest.Kind, level: Int, classes: List<String>): DailyQuest?

    fun log(text: String)
}

/** Raises whom the model has named, and notices if that leads nowhere. */
internal class Raiser(private val game: RaiseGame) {
    enum class Result {
        Raised,

        /** Nothing was used. The account was read again, so another answer may help. */
        Outdated,

        /** Somebody for whom the account was read already since the last one was raised, and that did not help */
        Failed,
    }

    /** For the report */
    val raised = mutableListOf<Int>()

    /**
     * Who should have been raised since somebody was the last time, but was not. If only the last one counted, a model that
     * names two of them in turn would go on forever.
     */
    private val stuck = mutableSetOf<Int>()

    /** @param step one that raises somebody */
    fun raise(step: NextStep): Result {
        val (servant, isDone) = when (step) {
            is NextStep.RaiseLevel -> return raiseLevel(step.servant)

            is NextStep.Ascend -> step.servant to game.ascend(step.servant, game.level(step.servant))

            is NextStep.RaiseSkill ->
                step.servant to game.raiseSkill(step.servant, game.level(step.servant), step.skill)

            else -> error("$step raises nobody")
        }
        if (isDone) return done(servant)
        val result = failed(servant, game::readItems)
        // The servant may have changed as well
        if (result != Result.Failed) game.readChanges()

        return result
    }

    private fun raiseLevel(servant: Int): Result {
        val before = game.level(servant)
        val isDone = game.raise(servant, before)
        val after = game.level(servant)
        // It can only rise, so this has an end
        if (!isDone && after > before) {
            game.log("No.$servant was at level $after already, not $before")
            return Result.Outdated
        }
        if (after <= before) {
            game.log("No.$servant was to be raised, but is still at level $after")
            // There may be fewer embers than was thought
            return failed(servant, game::readEmbers)
        }
        game.log("Raised No.$servant: level $before -> $after")

        return done(servant)
    }

    private fun done(servant: Int): Result {
        stuck.clear()
        raised += servant

        return Result.Raised
    }

    /** What is known of the account may be out of date. The second time for the same servant it is something else. */
    private fun failed(servant: Int, read: () -> Unit): Result {
        if (!stuck.add(servant)) return Result.Failed
        read()

        return Result.Outdated
    }
}
