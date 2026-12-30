package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.lib_automata.Pixels
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** What isn't read for certain is not saved, so one number is enough to refuse all of them. */
class ItemListReaderTest {
    /** @param xs and [ys] what is covered */
    private class Covered(private val phone: ItemListPhone, private val xs: IntRange, private val ys: IntRange) :
        MenuScreen by phone {
        private val picture = phone.look().screen.run {
            val covered = data.copyOf()
            for (y in ys) for (x in xs) for (c in 0..2) covered[(y * width + x) * 3 + c] = 110

            MenuPicture(Pixels(width, height, covered))
        }

        override fun look() = picture
        override fun wait(duration: Duration) = Unit
    }

    /** @param first how far the covered part begins above the middle of the last digit of 1,316, and @param last how far below */
    private fun read(first: Int, last: Int): List<Pair<String, Int>> {
        val (x, y) = 943 + 551 to 178 + 137

        return ItemScroller(Covered(ItemListPhone(BAG), x - 10..x + 10, y - first..y + last), READER).items()
            .map { it.key to it.count }
    }

    @Test
    fun `one number that can not be read refuses the whole list`() {
        assertEquals(BAG, read(first = 70, last = -60))
        for ((first, last) in listOf(22 to 22, 22 to 0, 0 to 22)) {
            assertFailsWith<ScanException>("$first $last") { read(first, last) }
        }
    }

    private companion object {
        val BAG = listOf("bone" to 33, "mana_prism" to 1316, "dust" to 116)
        val READER by lazy {
            ItemListReader(
                BAG.associate { (key, _) -> key to ItemListPhone.item(key) },
                ItemListPhone.LABEL,
                ItemListPhone.DIGITS.mapKeys { "${it.key}" },
            )
        }
    }
}
