package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPhone.At
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** Which lists are read in which order, on drawn screens. The game and the player's sorting have to be the same afterwards. */
class AccountWalkTest {
    private fun MenuScreen.walk(saved: Account = Account()) =
        AccountWalk(this, AccountSamples.readers, saved, ScanReport(), values = AccountValue.inLists)

    private fun Account.levels() = servants.associate { it.number to it.level }

    /** The lists begin with the lowest level and the oldest card, where nothing would be found. */
    @Test
    fun `what changed is read from the tops of the lists`() {
        val phone = AccountPhone(listOf(NEW) + OLD, isUp = true)
        val before = phone.orders.toMap()
        // Somebody at level 40 is in no list any more
        val saved = Account(OLD.map { it.copy(level = 60, skills = listOf(4, 4, 4)) } + OwnedServant(17, 40, 80))
        val now = phone.walk(saved).changes()

        assertEquals(listOf("SkillList Level", "SkillList Date", "AppendList Level", "Origins Np"), phone.seen)
        assertEquals(before, phone.orders.toMap())
        assertEquals(mapOf(2 to 80, 5 to 90, 77 to 70, 88 to 1, 17 to 40), now.levels())
        assertEquals(OLD.toSet(), now.servants.filter { it.number in now.levels() - 88 - 17 }.toSet())
    }

    @Test
    fun `all servants are read from every list once`() {
        val phone = AccountPhone(listOf(NEW) + OLD)
        val before = phone.orders.toMap()
        val now = phone.walk().servants()

        assertEquals(
            listOf("Origins Level", "Origins Np", "SkillList Date", "SkillList Level", "AppendList Level"),
            phone.seen,
        )
        assertEquals(before, phone.orders.toMap())
        assertEquals((OLD + NEW).toSet(), now.servants.toSet())
    }

    @Test
    fun `it stops at the first list of another account and sorts that back`() {
        val others = Account(listOf(OwnedServant(17, 90, 90), OwnedServant(37, 90, 90), OLD[0]))
        for ((read, list) in listOf(
            AccountWalk::changes to "SkillList Level",
            AccountWalk::servants to "Origins Level",
            { walk: AccountWalk -> walk.details {} } to "Origins Level",
        )) {
            val phone = AccountPhone(OLD, isUp = true)
            val before = phone.orders.toMap()

            assertFailsWith<OtherAccountException> { read(phone.walk(others)) }
            assertEquals(listOf(list), phone.seen)
            assertEquals(before, phone.orders.toMap())
        }
    }

    /** Nobody knows what is there then, so the sorting isn't put back either */
    @Test
    fun `nothing is tapped any more after a list was lost`() {
        for (read in listOf(
            AccountWalk::changes,
            AccountWalk::servants,
            { walk: AccountWalk -> walk.details {} },
        )) {
            val phone = AccountPhone(OLD, isUp = true)
            val tapsAfter = mutableListOf<Point>()
            var isLost = false
            val losing = object : MenuScreen by phone {
                override fun tap(x: Int, y: Int) = if (isLost) tapsAfter += Point(x, y) else phone.tap(x, y)

                override fun swipe(x: Int, fromY: Int, toY: Int) {
                    isLost = true
                    throw ScreenLostException("Something else is there")
                }
            }

            assertFailsWith<ScreenLostException> { read(losing.walk()) }
            assertEquals(emptyList(), tapsAfter)
        }
    }

    @Test
    fun `QP and items come from two menus`() {
        val bag = listOf("bone" to 33, "proof" to 43, "dust" to 116)
        val phone = AccountPhone(OLD, qp = 29_085_090, bag = ItemListPhone(bag))
        val now = phone.walk().items()

        assertEquals(29_085_090L, now.qp)
        assertEquals(bag, now.items.map { it.key to it.count })
    }

    @Test
    fun `without the QP the items are not read either`() {
        val phone = AccountPhone(OLD, qp = null, bag = ItemListPhone(listOf("bone" to 33)))

        assertFailsWith<ScanException> { phone.walk().items() }
        assertEquals(At.Skills, phone.at)
    }

    private companion object {
        val NEW = OwnedServant(88, 1, 50)
        val OLD = listOf(
            OwnedServant(5, 90, 90, np = 2, listOf(10, 6, 4), appends = listOf(0, 10, 0, 0, 0)),
            OwnedServant(77, 70, 90, np = 5, listOf(4, 5, 6), appends = listOf(0, 1, 0, 0, 0)),
            OwnedServant(2, 80, 90, np = 1, listOf(9, 9, 9), appends = listOf(1, 10, 0, 0, 0)),
        )
    }
}
