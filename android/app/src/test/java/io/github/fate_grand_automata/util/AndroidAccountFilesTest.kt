package io.github.fate_grand_automata.util

import android.content.ContextWrapper
import assertk.assertThat
import assertk.assertions.containsExactly
import assertk.assertions.isEmpty
import assertk.assertions.isEqualTo
import assertk.assertions.isFalse
import assertk.assertions.isNull
import assertk.assertions.isTrue
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantChange
import io.github.fate_grand_automata.scripts.fgagent.account.UnclearCard
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty
import io.github.fate_grand_automata.util.AndroidAccountFiles.SeenChange
import io.github.fate_grand_automata.util.AndroidAccountFiles.SeenChange.Step
import io.mockk.every
import io.mockk.mockk
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.IOException
import kotlin.test.Test
import kotlin.test.assertFailsWith

/** The file of an account that this version of the app can't read must not be lost. */
class AndroidAccountFilesTest {
    @TempDir
    lateinit var phone: File

    private val book by lazy { AccountBook(phone) { emptyMap<String, Any>() } }

    private val files by lazy(::started)

    /** As after a new start of the app. Nothing here asks Android for anything. */
    private fun started(): AndroidAccountFiles {
        val context = ContextWrapper(null)

        return AndroidAccountFiles(
            context,
            GameData(
                context,
                mockk {
                    every { gameServer } returns GameServer.Kr
                },
            ),
            book,
        )
    }

    private val file get() = File(book.folder, "account.json")

    /** The settings of the account are there too. */
    private val names get() = book.folder.list()!!.filter { it.startsWith("account") }.sorted()

    /** With a card to ask about, because the last answer takes a notification of Android away */
    private val scanned = Account(
        servants = listOf(OwnedServant(2, level = 80, maxLevel = 90)),
        unclear = listOf(UnclearCard(AccountPart.Servants, guess = 3)),
        readAt = mapOf(AccountPart.Servants to 50L),
    )

    /** A scan that was stopped goes on with the next one, and the user wants to hear of both. */
    @Test
    fun whatHasChangedStaysUntilItWasSeen() {
        fun merlin(level: Int, np: Int = 1) = OwnedServant(150, level = level, maxLevel = 90, np = np)
        val artoria = OwnedServant(2, level = 1, maxLevel = 50)
        files.keepChanges(listOf(ServantChange(merlin(60), merlin(70)), ServantChange(null, artoria)))
        val before = files.changes
        files.keepChanges(
            listOf(ServantChange(merlin(70), merlin(80, np = 2)), ServantChange(artoria, artoria.copy(level = 20))),
        )

        // The pages load the account again
        assertThat(files.changes).isEqualTo(before + 1)
        assertThat(started().seenChanges).containsExactly(
            SeenChange(150, listOf(Step("Level", "60", "80"), Step("Np", "1", "2"))),
            SeenChange(2, emptyList()),
        )
        files.forgetChanges()
        assertThat(started().seenChanges).isEmpty()
    }

    @Test
    fun anUnreadableFileIsKeptBesideTheNewOne() {
        file.writeText(NEWER)
        assertThat(files.account()).isEqualTo(Account())
        files.save(scanned)

        assertThat(files.account().servants).isEqualTo(scanned.servants)
        assertThat(names).containsExactly("account.json", "account.unreadable-1.json")
        assertThat(File(book.folder, "account.unreadable-1.json").readText()).isEqualTo(NEWER)

        // The one of before stays when it happens again
        file.writeText(HALF)
        files.save(scanned)
        assertThat(names).containsExactly("account.json", "account.unreadable-1.json", "account.unreadable-2.json")
        assertThat(File(book.folder, "account.unreadable-1.json").readText()).isEqualTo(NEWER)
        assertThat(File(book.folder, "account.unreadable-2.json").readText()).isEqualTo(HALF)
    }

    @Test
    fun whatARunNotesOnTheWayLeavesAnUnreadableFileAlone() {
        file.writeText(NEWER)
        val members = listOf(PartyMember(2, 80))

        files.setPartyLimit(100)
        files.setStoryParty(15, members)
        files.setOwnParty(1, SeenParty.put(members))
        files.setMysticCodes(listOf("chaldea"))
        files.setChapterDone("war_100", "1")
        files.forgetProgress(book.chosen.id)

        assertThat(names).containsExactly("account.json")
        assertThat(file.readText()).isEqualTo(NEWER)
    }

    @Test
    fun anUnreadableFileStaysWhereItIsIfTheNewOneCantBeWritten() {
        file.writeText(NEWER)
        // In the way of what is written first
        File(book.folder, "account.part").mkdirs()

        assertFailsWith<IOException> { files.save(scanned) }
        assertThat(file.readText()).isEqualTo(NEWER)
    }

    @Test
    fun anAccountThatWasNeverReadIsNoProblem() {
        assertThat(files.account()).isEqualTo(Account())
        assertThat(files.tellsUnreadable()).isFalse()
        assertThat(files.entries.single().isUnreadable).isFalse()

        files.save(scanned)
        assertThat(files.tellsUnreadable()).isFalse()
        assertThat(names).containsExactly("account.json")
    }

    @Test
    fun theUserHearsOfItWhileItIsUnreadable() {
        file.writeText(NEWER)
        assertThat(files.tellsUnreadable()).isTrue()

        files.save(scanned)
        assertThat(files.tellsUnreadable()).isFalse()
    }

    @Test
    fun theUserHearsOfItOnceAfterARunHasReadTheAccountAgain() {
        file.writeText(NEWER)
        files.save(scanned)

        assertThat(files.tellsUnreadable()).isTrue()
        assertThat(files.tellsUnreadable()).isFalse()
    }

    @Test
    fun theUserStillHearsOfItIfTheAppHasEndedBefore() {
        file.writeText(NEWER)
        files.save(scanned)

        val later = started()
        assertThat(later.tellsUnreadable()).isTrue()
        assertThat(later.tellsUnreadable()).isFalse()
        assertThat(started().tellsUnreadable()).isFalse()
    }

    @Test
    fun anUnreadableAccountIsNotExportedAsAnEmptyOne() {
        file.writeText(NEWER)
        assertThat(files.export()).isNull()

        file.writeText(scanned.toJson())
        assertThat(files.export()).isEqualTo(scanned.toJson())
    }

    @Test
    fun theListOfAccountsKnowsWhichOneIsUnreadable() {
        file.writeText(NEWER)
        book.add("")
        file.writeText(scanned.toJson())

        assertThat(files.entries.map { it.isUnreadable }).containsExactly(true, false)
        assertThat(files.entries.map { it.servants }).containsExactly(0, 1)
    }

    private companion object {
        /** Something that this version expects to be a list */
        const val NEWER = """{"servants":{"2":{"level":80}},"partyLimit":100}"""

        /** The end is missing. */
        const val HALF = """{"servants":[{"number":2,"lev"""
    }
}
