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
        isGuest: Boolean = false,
    ) = Support(Location(), level, isGood, isBad, tables.find(SERVANTS.getValue(stars)).takeIf { isKnown }, isGuest)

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

        /** Scrolling at the end changes nothing. */
        override fun look() = lists[tab]?.let { it.getOrNull(depth) ?: it.last() }.orEmpty()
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
        assertEquals(listOf("All"), list.done)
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
        // The second time the list has not moved, so that was the end
        assertEquals(
            listOf(
                "All",
            ) + listOf("Archer", "scroll", "scroll", "All", "scroll", "scroll") + listOf("Archer", "scroll"),
            list.done,
        )
    }

    private val weak = List(9) { listOf(support(40 + it, 4, isGood = true)) }

    @Test
    fun scrollsDownFourTimes() {
        val strong = support(90, isGood = true)
        fun pick(at: Int) = SupportPicker(
            FakeList(listOf(Archer), All to weak.take(1), Archer to weak.take(at) + listOf(listOf(strong))),
        ).pick()

        assertEquals(strong, pick(at = 4))
        assertEquals(44, pick(at = 5)?.level)
    }

    @Test
    fun viewsWithOnlyGuestsDoNotCount() {
        val guests = List(9) { listOf(support(10 + it, 3, isGuest = true)) }
        val strong = support(90, isGood = true)
        val list = FakeList(
            listOf(Archer),
            All to guests.take(1),
            Archer to guests.take(2) + weak.take(4) + listOf(listOf(strong)),
        )

        assertEquals(strong, SupportPicker(list).pick())
        assertEquals(listOf("All", "Archer") + List(6) { "scroll" }, list.done)

        // If there is nobody else, it does not go on for ever
        val only = FakeList(listOf(Archer), All to guests, Archer to guests)
        assertEquals(17, SupportPicker(only).pick()?.level)
        assertEquals(7 * 2 + 7, only.done.count { it == "scroll" })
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

    /**
     * Wants one of them, or nobody
     *
     * @param isGreat whether nobody else could be better
     */
    private class FakeChooser(
        private val wanted: StoryFriend?,
        private val isGreat: Boolean = false,
        private val tabs: List<SupportClass> = emptyList(),
    ) : FriendChooser {
        val askedAtOnce = mutableListOf<List<Int>>()
        var asked: List<StoryFriend>? = null
        var forgets = 0

        override fun tabs(good: List<SupportClass>) = tabs + good

        override fun chooseAtOnce(friends: List<StoryFriend>): StoryFriend? {
            askedAtOnce += friends.map { it.servant }

            return wanted?.takeIf { isGreat && it in friends }
        }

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
        assertEquals(listOf(2 to 120, 3 to 110, 2 to 90, 15 to 50), chooser.asked?.map { it.servant to it.level })
        assertEquals(listOf(listOf(2), listOf(3), listOf(2), listOf(15)), chooser.askedAtOnce)
        assertEquals(0, chooser.forgets)
        // Still in view at the end of the last list
        assertEquals(listOf("All", "scroll", "scroll", "Archer", "scroll", "scroll"), list.done)
    }

    @Test
    fun theSearchStopsAtSomebodyWhoIsGoodEnough() {
        val wanted = support(50, 3)
        val list = FakeList(
            listOf(Archer),
            All to listOf(listOf(support(120)), listOf(support(110, 4), wanted), listOf(support(100))),
        )

        assertEquals(wanted, SupportPicker(list, FakeChooser(StoryFriend(15, 50), isGreat = true)).pick())
        assertEquals(listOf("All", "scroll"), list.done)
    }

    @Test
    fun theTabsOfTheWishesAreLookedAtAndTheNearestPlaceIsGoneBackTo() {
        val wanted = support(50, 3)
        val list = FakeList(
            listOf(Lancer),
            All to listOf(listOf(support(120)), listOf(support(110, 4)), listOf(wanted), listOf(support(100))),
            Saber to listOf(listOf(support(90)), listOf(wanted), listOf(support(80))),
            Lancer to listOf(listOf(support(70))),
        )

        assertEquals(wanted, SupportPicker(list, FakeChooser(StoryFriend(15, 50), tabs = listOf(Saber))).pick())
        assertEquals(
            listOf("All") + List(4) { "scroll" } + "Saber" + List(3) { "scroll" } +
                listOf("Lancer", "scroll") + listOf("Saber", "scroll"),
            list.done,
        )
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
        for (last in 0..2) {
            var depth = 0
            val list = object : SupportList {
                override fun open(tab: SupportClass) = true.also { depth = 0 }
                override fun scrollDown() {
                    depth++
                }
                override fun look() = if (depth ==
                    if (chooser.asked == null) 1 else last
                ) {
                    listOf(strong, wanted)
                } else {
                    listOf(strong)
                }
                override fun goodClasses() = emptyList<SupportClass>()
                val chooser = FakeChooser(StoryFriend(15, 50))
            }

            assertEquals(wanted, SupportPicker(list, list.chooser).pick())
            assertEquals(last, depth)
            assertEquals(0, list.chooser.forgets)
        }
    }

    @Test
    fun ifTheChosenOneIsGoneTheStrongestIsPickedAndThePlanForgotten() {
        val strong = support(120)
        val list = object : SupportList {
            private var looks = 0

            override fun open(tab: SupportClass) = true
            override fun scrollDown() = Unit
            override fun look() = listOf(strong, support(50, 3)).take(if (looks++ < 1) 2 else 1)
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
