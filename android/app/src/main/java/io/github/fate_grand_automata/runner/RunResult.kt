package io.github.fate_grand_automata.runner

/**
 * What the user is told when a run has ended.
 *
 * @param notes more about it, or empty
 */
class RunResult(val title: String, val notes: String, val rows: List<Row>) {
    /**
     * @param share how much of it is done, from 0 to 1, for a bar below the row. `null` without one
     * @param isInApp whether the page of the account tells more about it
     */
    class Row(val name: String, val value: String, val share: Float? = null, val isInApp: Boolean = false)

    /** All of it as text, for the notification and the log */
    val text
        get() = (listOf(title, notes).filter { it.isNotEmpty() } + rows.map { "${it.name}: ${it.value}" })
            .joinToString("\n")

    companion object {
        /** The end of a sentence in the middle of a line. Not every point is one, as in "No.12" and "Lv. 80". */
        private val END = Regex("""(?<=[.!?])(?<!Lv\.) +""")

        /**
         * The first sentence of the [message] is the title.
         *
         * @param about what it is about, e.g. a quest. `null` if there is nothing to say
         */
        fun of(message: String, rows: List<Row> = emptyList(), about: String? = null): RunResult {
            val lines = message.trim().split("\n", limit = 2)
            val sentences = lines.first().split(END, limit = 2)
            val more = sentences.drop(1) + lines.drop(1)

            return RunResult(
                sentences.first().removeSuffix("."),
                (listOfNotNull(about) + more).joinToString("\n").trim(),
                rows,
            )
        }
    }
}
