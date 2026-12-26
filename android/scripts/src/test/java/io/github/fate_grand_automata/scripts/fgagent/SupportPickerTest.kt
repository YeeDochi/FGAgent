package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.enums.SupportClass.All
import io.github.fate_grand_automata.scripts.enums.SupportClass.Archer
import io.github.fate_grand_automata.scripts.enums.SupportClass.Lancer
import io.github.fate_grand_automata.scripts.enums.SupportClass.Saber
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.lib_automata.Location
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Same cases as `tests/test_support_pick.py` in FGAgent */
class SupportPickerTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())

    private fun support(
        level: Int,
        stars: Int = 5,
        isGood: Boolean = false,
        isBad: Boolean = false,
        isKnown: Boolean = true,
    ) = Support(Location(), level, isGood, isBad, tables.find(SERVANTS.getValue(stars)).takeIf { isKnown })

    /** @param lists for every tab what is seen at first, after scrolling once, ... */
    private class FakeList(val good: List<SupportClass>, vararg lists: Pair<SupportClass, List<List<Support>>>) :
        SupportList {
        private val lists = lists.toMap()
        private var tab = All
        private var depth = 0
        val done = mutableListOf<String>()

        override fun open(tab: SupportClass): Boolean {
            this.tab = tab
            depth = 0
            done += tab.name

            return tab in lists
        }

        override fun scrollDown() {
            depth++
            done += "scroll"
        }

        override fun look() = lists[tab]?.getOrNull(depth).orEmpty()
        override fun goodClasses() = good
    }

    @Test
    fun levelCountsMostThenStarsThenClass() {
        assertTrue(support(120, 3).strength > support(18, 5, isGood = true).strength)
        assertTrue(support(90, 5).strength > support(90, 4).strength)
        assertTrue(support(90, 4).strength > support(90, 3).strength)
        assertTrue(support(90, isGood = true).strength > support(90).strength)
        assertEquals(support(90).strength, support(90, isGood = true, isBad = true).strength)
        assertTrue(support(90).strength > support(90, isBad = true).strength)
        assertTrue(support(80, 4, isGood = true).strength >= Support.ENOUGH)
        assertTrue(support(80, 4).strength < Support.ENOUGH)
    }

    @Test
    fun whoIsNotKnownIsWorthLess() {
        val unknown = listOf(120, 90).map { support(it, isGood = true, isKnown = false).strength }

        assertTrue(support(100, 3).strength > unknown[0])
        assertTrue(unknown[0] > unknown[1])
        assertTrue(unknown[1] > support(18, 5, isGood = true).strength)
    }

    @Test
    fun strongOneIsTakenAtOnce() {
        val strong = support(90)
        val list = FakeList(emptyList(), All to listOf(listOf(support(18, 3), strong)))

        assertEquals(strong, SupportPicker(list).pick())
        assertEquals(listOf("All", "All"), list.done)
    }

    @Test
    fun goodClassesComeFirst() {
        val strong = support(100, isGood = true)
        val list = FakeList(
            listOf(Archer),
            All to listOf(listOf(support(18, 3), support(60))),
            Archer to listOf(listOf(support(60, 3, isGood = true)), listOf(strong)),
        )

        assertEquals(strong, SupportPicker(list).pick())
        assertEquals(listOf("All", "Archer", "scroll"), list.done)
    }

    @Test
    fun goesBackToTheBestOneIfNobodyIsStrong() {
        val best = support(50, 4, isGood = true)
        val list = FakeList(
            listOf(Archer),
            All to listOf(listOf(support(18, 3)), listOf(support(30, 3))),
            Archer to listOf(listOf(support(40, 4, isGood = true)), listOf(best)),
        )

        assertEquals(best, SupportPicker(list).pick())
        assertEquals(listOf("All", "Archer", "scroll", "All", "scroll", "Archer", "scroll"), list.done)
    }

    @Test
    fun onlyLooksAtTwoGoodClassesAndNotFurtherIfOneIsEmpty() {
        val list = FakeList(
            listOf(Saber, Archer, Lancer),
            All to listOf(listOf(support(18, 3))),
            Archer to listOf(listOf(support(20, 3))),
        )

        assertEquals(20, SupportPicker(list).pick()?.level)
        assertEquals(listOf("All", "Saber", "Archer", "scroll", "All", "scroll", "Archer"), list.done)
    }

    @Test
    fun nobodyIsPickedIfNothingCanBeRead() {
        assertNull(SupportPicker(FakeList(emptyList())).pick())
        assertNull(SupportPicker(FakeList(listOf(Archer), All to listOf(emptyList()))).pick())
    }

    /** Wants one of them, or nobody */
    private class FakeChooser(private val wanted: StoryFriend?) : FriendChooser {
        var asked: List<StoryFriend>? = null
        var forgets = 0

        override fun choose(friends: List<StoryFriend>): StoryFriend? {
            asked = friends

            return wanted
        }

        override fun forget() {
            forgets++
        }
    }

    @Test
    fun theOneWhoIsWantedIsPickedAfterALookAtAll() {
        val wanted = support(50, 3)
        val list = FakeList(
            listOf(Archer),
            All to listOf(listOf(support(120)), listOf(support(110, 4))),
            Archer to listOf(listOf(support(90), support(80, isKnown = false)), listOf(wanted, support(90))),
        )
        val chooser = FakeChooser(StoryFriend(15, 50))

        assertEquals(wanted, SupportPicker(list, chooser).pick())
        // Everybody who is known, once
        assertEquals(listOf(2 to 90, 15 to 50, 2 to 120, 3 to 110), chooser.asked?.map { it.servant to it.level })
        assertEquals(0, chooser.forgets)
        assertEquals(listOf("All", "Archer", "scroll", "All", "scroll", "Archer", "scroll"), list.done)
    }

    @Test
    fun withoutAChoiceTheStrongestIsPicked() {
        val strong = support(120)
        val list = FakeList(emptyList(), All to listOf(listOf(support(60), strong)))
        val chooser = FakeChooser(null)

        assertEquals(strong, SupportPicker(list, chooser).pick())
        assertEquals(0, chooser.forgets)
    }

    /** The game does not stop scrolling at the same place every time. */
    @Test
    fun theOneWhoIsWantedIsFoundWhereverTheListStops() {
        val wanted = support(50, 3)
        val strong = support(120)
        for (last in 4..6) {
            var looks = 0
            val list = object : SupportList {
                override fun open(tab: SupportClass) = true
                override fun scrollDown() = Unit
                override fun look() = if (++looks == 3 || looks == last) listOf(strong, wanted) else listOf(strong)
                override fun goodClasses() = emptyList<SupportClass>()
            }
            val chooser = FakeChooser(StoryFriend(15, 50))

            assertEquals(wanted, SupportPicker(list, chooser).pick())
            assertEquals(last, looks)
            assertEquals(0, chooser.forgets)
        }
    }

    @Test
    fun ifTheChosenOneIsGoneTheStrongestIsPickedAndThePlanForgotten() {
        val strong = support(120)
        val list = object : SupportList {
            private var looks = 0

            override fun open(tab: SupportClass) = true
            override fun scrollDown() = Unit
            override fun look() = listOf(strong, support(50, 3)).take(if (looks++ < 3) 2 else 1)
            override fun goodClasses() = emptyList<SupportClass>()
        }
        val chooser = FakeChooser(StoryFriend(15, 50))

        assertEquals(strong, SupportPicker(list, chooser).pick())
        assertEquals(1, chooser.forgets)
    }

    private companion object {
        /** Collection numbers by stars */
        val SERVANTS = mapOf(3 to "15", 4 to "3", 5 to "2")
    }
}
