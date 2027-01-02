package io.github.fate_grand_automata.scripts.fgagent.account

import org.junit.jupiter.api.Test
import kotlin.math.abs
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Real screens of the Enhance menu in both shapes. No place in the code knows how long the screen is. */
class EnhancePlacesTest {
    private val places = EnhancePlaces(AccountSamples.readers.menus)

    private class Seen(val file: String, val button: Point, val skills: Int? = null, val recommended: Point? = null)

    private val screens = listOf(
        // The button can be tapped, or not, and it is somewhere in between while it grows and shrinks
        Seen("raises-00", Point(1711, 1002), skills = 389),
        Seen("raises-02", Point(1711, 1002), skills = 389),
        Seen("raises-03", Point(1711, 1002)),
        Seen("raises-06", Point(1711, 1002)),
        Seen("raises-09", Point(1711, 1002), skills = 389),
        Seen("levels-00", Point(1711, 1002), recommended = Point(1634, 253)),
        Seen("levels-02", Point(1711, 1002), recommended = Point(1634, 253)),
        Seen("wide-skill-empty", Point(2044, 957), skills = 357),
        Seen("wide-skill-servant", Point(2044, 957), skills = 357),
        Seen("wide-skill-after", Point(2044, 957), skills = 357),
        Seen("wide-level-empty", Point(2044, 957), recommended = Point(1844, 223)),
        Seen("wide-level-servant", Point(2044, 957), recommended = Point(1844, 223)),
        Seen("wide-level-after", Point(2044, 957), recommended = Point(1844, 223)),
    )

    private fun Point?.isNear(other: Point) = this != null && abs(x - other.x) <= 3 && abs(y - other.y) <= 3

    @Test
    fun `the places are found in both shapes of the screen`() {
        for (seen in screens) {
            val picture = AccountSamples.picture("${seen.file}.png")
            val button = places.button(picture)
            assertTrue(button.isNear(seen.button), "${seen.file}: $button")

            val recommended = places.recommended(picture)
            if (seen.recommended == null) {
                assertNull(recommended, seen.file)
            } else {
                assertTrue(recommended.isNear(seen.recommended), "${seen.file}: $recommended")
            }

            val skills = places.skills(picture)
            assertEquals(seen.skills != null, skills != null, seen.file)
            val middle = picture.stage.shift(Side.Middle)
            skills?.zip(listOf(706, 1138, 1570))?.forEach { (skill, x) ->
                assertTrue(skill.isNear(Point(x + middle, seen.skills!!)), "${seen.file}: $skill")
            }
        }
    }

    @Test
    fun `the QP is read in both shapes of the screen`() {
        val readers = AccountSamples.readers
        for ((file, needed, qp) in listOf(
            Triple("raises-00", 200_000, 29_085_090),
            Triple("raises-06", 300_000, 28_985_090),
            Triple("levels-00", 0, null),
            Triple("wide-skill-servant", 200_000, 33_208_090),
            Triple("wide-skill-after", 400_000, 33_008_090),
            Triple("wide-level-servant", 0, 33_008_090),
            Triple("wide-level-after", 0, 32_972_890),
        )) {
            val picture = AccountSamples.picture("$file.png")
            assertEquals(needed, readers.neededQp(picture), file)
            if (qp != null) assertEquals(qp.toLong(), readers.qp(picture), file)
        }
    }

    @Test
    fun `they are not found on other screens`() {
        for (file in listOf(
            "levels-01",
            "wide-menu",
            "wide-level-list",
            "wide-skill-list",
            "wide-skill-result-2",
            "wide-level-result-2",
        )) {
            val picture = AccountSamples.picture("$file.png")
            assertNull(places.button(picture), file)
            assertNull(places.recommended(picture), file)
            assertNull(places.skills(picture), file)
            assertNull(places.qp(picture), file)
            assertNull(places.neededQp(picture), file)
        }
    }
}
