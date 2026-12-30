package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * A card that could not be read for certain. The scan goes on without it, and the user says in the app what it is.
 *
 * @param guess the collection number of the one that it looks like, 0 = nobody knows. A part has only one card for it
 * @param isKnown whether it is that one for certain, so that only some of its levels are missing
 * @param level like all the others here, `null` if it could not be read
 * @param skills as the game shows them, 0 = not unlocked yet
 * @param limitBreaks only of a Craft Essence
 * @param cards how many of them there are
 * @param picture the file that shows what the game had there. Empty if there is none
 * @param look the same before it is saved
 */
@Serializable
data class UnclearCard(
    val part: AccountPart,
    val guess: Int,
    val isKnown: Boolean = false,
    val level: Int? = null,
    val maxLevel: Int? = null,
    val np: Int? = null,
    val skills: List<Int>? = null,
    val appends: List<Int>? = null,
    val limitBreaks: Int? = null,
    val cards: Int = 1,
    val picture: String = "",
    @Transient val look: Pixels? = null,
)

/** Without [card], which was none that counts */
fun Account.without(card: UnclearCard) = copy(unclear = unclear.filter { it != card })

private fun Account.answered(card: UnclearCard, number: Int): Account {
    // One that was not read in one list may be somebody else in another one
    val left = unclear.filter { it != card && !(it.isKnown && it.part == card.part && it.guess == number) }
    val known = answers[card.part].orEmpty()

    return copy(
        unclear = left,
        answers = if (card.isKnown || card.guess == 0) {
            answers
        } else {
            answers + (card.part to known + (card.guess to number))
        },
    )
}

/**
 * The user says that [card] is this servant. The next scan will know it.
 *
 * @param servant with the levels that the user saw on the page and has changed or left as they are, so they always count. If the
 * account knows better ones than the card shows, the page fills in those.
 */
fun Account.with(card: UnclearCard, servant: OwnedServant): Account {
    val before = servants.firstOrNull { it.number == servant.number }
        ?: return answered(card, servant.number).copy(servants = servants + servant)
    // Otherwise it was counted for the one whom it looked like
    val isCounted = card.isKnown && card.guess == servant.number
    val now = servant.copy(
        cards = if (isCounted) servant.cards else maxOf(before.cards, servant.cards),
        details = before.details,
        others = before.others,
    )

    return answered(card, servant.number).copy(servants = servants.map { if (it === before) now else it })
}

/** The user says that [card] is this Craft Essence, with these [limitBreaks] and this [level]. */
fun Account.with(card: UnclearCard, essence: Int, limitBreaks: Int, level: Int): Account {
    val new = OwnedCraftEssence(essence, card.cards, limitBreaks, level, fullCopies = if (limitBreaks == 4) 1 else 0)
    val before = craftEssences.firstOrNull { it.number == essence }
    val now = if (before == null) {
        new
    } else {
        maxOf(before, new, compareBy({ it.limitBreaks }, { it.level }))
            .copy(copies = before.copies + new.copies, fullCopies = before.fullCopies + new.fullCopies)
    }

    val all = if (before == null) craftEssences + now else craftEssences.map { if (it === before) now else it }

    return answered(card, essence).copy(craftEssences = all)
}

/** Three images for blue, green and red */
internal fun pixelsOf(colors: List<GrayImage>): Pixels {
    val (width, height) = colors[0].width to colors[0].height
    val data = ByteArray(width * height * 3) { i ->
        colors[i % 3][i / 3 % width, i / 3 / width].toDouble().round().coerceIn(0, 255).toByte()
    }

    return Pixels(width, height, data)
}

/** As a file that every browser can show */
fun Pixels.toBmp(): ByteArray {
    val line = (width * 3 + 3) / 4 * 4
    val file = ByteBuffer.allocate(BMP_HEAD + line * height).order(ByteOrder.LITTLE_ENDIAN)
    file.put('B'.code.toByte()).put('M'.code.toByte()).putInt(file.capacity()).putInt(0).putInt(BMP_HEAD)
    // A negative height means that the first row is the upper one
    file.putInt(40).putInt(width).putInt(-height).putShort(1).putShort(24)
    for (y in 0 until height) {
        file.position(BMP_HEAD + y * line)
        for (x in 0 until width) for (c in 0..2) file.put(this[x, y, if (channels == 3) c else 0].toByte())
    }

    return file.array()
}

private const val BMP_HEAD = 54
