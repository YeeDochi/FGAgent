package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.NameLine
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.QuestRowReader
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStoryBattle
import io.github.fate_grand_automata.scripts.fgagent.decks.SideQuest
import io.github.fate_grand_automata.scripts.hud.GrayImage

/**
 * The row of a quest in a list. All lists of the game have the same rows.
 *
 * @param x the upper left corner of the part with its name, and [y]
 */
class QuestRow(val picture: MenuPicture, val x: Int, val y: Int)

/**
 * Tells which of the quests outside the main story a row is, by its name. As for the story, this doesn't read letters: it asks for
 * each name that is known how well it fits.
 */
class SideQuestReader(private val letters: QuestLetters, private val quests: List<SideQuest>) {
    /**
     * The battles that can come now. Several if it isn't clear which one of them, and none if the quest isn't known.
     *
     * @param kinds of quests that can be in this list
     */
    fun read(row: QuestRow, kinds: Set<SideQuest.Kind>): List<DeckStoryBattle> {
        val there = quests.filter { it.kind in kinds }.groupBy { it.name }
        val names = QuestRowReader.best(scores(row, there.keys))

        return names.flatMap(there::getValue).flatMap { it.battles(won(row, it)?.plus(1)) }
    }

    /** How well each name fits, the best first */
    internal fun scores(row: QuestRow, names: Set<String>) = QuestRowReader.scores(letters, ink(row), names, MIN_INK)

    /**
     * The same for a daily quest. The list was read already, and only embers have several quests of the same level. In a campaign
     * there is something before their name.
     */
    fun read(quest: DailyQuest, row: QuestRow?): List<DeckStoryBattle> {
        val kind = when (quest.kind) {
            DailyQuest.Kind.Embers -> SideQuest.Kind.Embers
            DailyQuest.Kind.Training -> SideQuest.Kind.Training
            DailyQuest.Kind.Qp -> SideQuest.Kind.Qp
        }
        val there = quests.filter {
            it.kind == kind && it.level == quest.level && (quest.className == null || it.className == quest.className)
        }
        if (there.size < 2 || row == null) return there.flatMap { it.battles }
        val scores = endScores(row, there.map { it.name })
        val isClear = scores.size == 1 || scores[0].second - scores[1].second >= MIN_LEAD
        val name = scores.firstOrNull()?.takeIf { isClear && it.second >= MIN_END }?.first

        return there.filter { name == null || it.name == name }.flatMap { it.battles }
    }

    /** How well the name in the row ends with each of these, the best first */
    internal fun endScores(row: QuestRow, names: List<String>): List<Pair<String, Double>> {
        val line = NameLine.of(letters, ink(row), QuestRowReader.GAP, MIN_INK) ?: return emptyList()

        return names.filter(letters::hasAll).map { it to line.endScore(it) }.sortedByDescending { it.second }
    }

    private fun ink(row: QuestRow): GrayImage {
        val ink = row.picture.ink(row.x, row.y, NAME_WIDTH, NAME_HEIGHT, PlaceReader.NAME)
        // A label above the row may reach into it
        val first = (0 until ink.height).firstOrNull { y -> (0 until ink.width).none { ink[it, y] >= MIN_INK } } ?: 0

        return ink.part(0, first, ink.width, ink.height - first)
    }

    /** How many battles of the quest are won. `null` if that isn't clear, or if this list does not say it */
    internal fun won(row: QuestRow, quest: SideQuest): Int? {
        // It is measured on this size, which is the one of a run
        if (quest.phases < 2 || row.picture.screen.height != QuestRowReader.HEIGHT) return null

        return QuestRowReader.won(row.picture.screen, QuestRowReader.tap(row.x, row.y), quest.phases)
            ?.takeIf { it < quest.phases }
    }

    private companion object {
        // The level comes after it
        const val NAME_WIDTH = 500
        const val NAME_HEIGHT = 51

        /** The golden background of the interludes is brighter than what is behind the names of the story. */
        const val MIN_INK = 80f

        // Right ones have 0.82 or more, and 0.035 more than the next. They only differ in two small letters
        const val MIN_END = 0.60
        const val MIN_LEAD = 0.01
    }
}
