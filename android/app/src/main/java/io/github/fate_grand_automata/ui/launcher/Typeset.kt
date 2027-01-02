package io.github.fate_grand_automata.ui.launcher

/**
 * The text with its lines: every sentence begins one, and what belongs together stays on one, like "80 → 90" and "(서번트)을".
 * `typeset` in `app.js` does the same.
 */
internal fun String.typeset() = replace(SENTENCE, "\n")
    .replace(" → ", "$FIXED_SPACE→$FIXED_SPACE")
    .replace(" · ", "$FIXED_SPACE· ")
    .replace(SHORT) { it.groupValues[1] + FIXED_SPACE }
    .replace(EQUALS, "$JOINER=")
    .replace(CLOSES) { it.value + JOINER }

private const val FIXED_SPACE = "\u00A0"
private const val JOINER = "\u2060"

/** The space after a Korean sentence */
private val SENTENCE = Regex("""(?<=[가-힣%]\.) (?=\S)""")
private val SHORT = Regex("""(오전|오후|Lv\.|\d월|(?<![가-힣])[못안]) (?=[\d가-힣])""")
private val EQUALS = Regex("""(?<=[가-힣])=""")

/** A particle follows */
private val CLOSES = Regex("""[)’”⋮▶](?=[가-힣])""")
