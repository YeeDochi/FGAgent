package io.github.fate_grand_automata.util

import android.content.Context
import androidx.core.app.NotificationManagerCompat
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.data.GameData
import io.github.fate_grand_automata.data.GameParts
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.runner.LaplaceTalk
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.ScanMemory
import io.github.fate_grand_automata.scripts.fgagent.account.ServantChange
import io.github.fate_grand_automata.scripts.fgagent.account.UnclearCard
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import timber.log.Timber
import java.io.File
import java.io.IOException
import javax.inject.Inject
import javax.inject.Singleton

/** The account that is chosen in the [book]. It is only for the app itself, so nobody else can read it. */
@Singleton
class AndroidAccountFiles @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val data: GameData,
    private val book: AccountBook,
) : AccountFiles {
    /** The pages show an account without its game, so what it is made of follows the account */
    private val parts get() = GameParts(data, isJapanese)
    private val file get() = File(book.folder, FILE)
    private val looks get() = CardLooks(File(book.folder, "unclear"))

    override val catalog by data.made(::isJapanese) { parts.catalog }

    // Large, and only needed while the account is read
    override val craftEssenceFaces get() = parts.craftEssenceFaces
    override val materialFaces get() = parts.materialFaces

    override val values = AccountValue.allBut(BuildConfig.ACCOUNT_NOT_READ)

    @Volatile
    override var scan = AccountScan.Everything

    /** Whether the user has already chosen [scan] on the pages of the app */
    @Volatile
    var isAsked = false
        private set

    /** Whether the account is being read right now */
    @Volatile
    var isReading = false

    /** Whether anything runs that needs the account to stay the same */
    @Volatile
    var isRunning = false

    /** Grows with every part that is read, and when it is about another account */
    @Volatile
    var changes = 0
        private set

    private var lastServer: Pair<List<Any>, Boolean?>? = null

    /** Whether the chosen account is on the Japanese server. One that was never read is on that of the game */
    val isJapanese: Boolean
        @Synchronized get() {
            val file = file
            val state = listOf(file, file.lastModified(), file.length())
            val known = lastServer?.takeIf { it.first == state }
                ?: (
                    state to
                        account().takeIf { it.servants.isNotEmpty() || it.server != null }?.isOn(GameServer.Jp.Original)
                    )
                    .also { lastServer = it }

            return known.second ?: data.isJapanese
        }

    private var remembered: Pair<File, ScanMemory>? = null

    /** Each account has its own. */
    override val memory
        @Synchronized get() = remembered?.takeIf { it.first == book.folder }?.second
            ?: ScanMemory().also { remembered = book.folder to it }

    val exists get() = file.isFile

    /** Folders of the accounts of which the pages have said that they can't be read */
    private val told = mutableSetOf<File>()

    /** Is there as long as they still have to. It is a file, because the app may end before anybody opens them. */
    private fun untold(folder: File) = File(folder, "unreadable.untold")

    fun ask(scan: AccountScan) {
        this.scan = scan
        isAsked = true
    }

    @Synchronized
    override fun account(): Account = parse(file) ?: Account()

    private fun parse(file: File) = try {
        file.takeIf { it.isFile }?.let { Account.parse(it.readText()) }
    } catch (e: IllegalArgumentException) {
        Timber.w(e, "The account is from another version of the app")
        null
    }

    /** Something is there, but this version of the app doesn't understand it. Another one may. */
    private fun isUnreadable(file: File) = file.isFile && parse(file) == null

    /**
     * Whether the pages have to say that the file of the account can't be read: as long as it is like that, and once if
     * a new one came in its place before anybody looked.
     */
    @Synchronized
    fun tellsUnreadable(): Boolean {
        val folder = book.folder
        val isLate = untold(folder).delete()
        if (!isUnreadable(file)) return isLate
        told += folder

        return true
    }

    /** The account for a file of the user. `null` if there is none that can be read */
    @Synchronized
    fun export() = parse(file)?.toJson()

    @Synchronized
    override fun save(account: Account) {
        isAsked = false
        keep(account)
    }

    /**
     * What the user says about a card that was not certain.
     *
     * @param change gets the account and that card
     * @return `false` if it isn't there any more, because somebody has already answered
     */
    @Synchronized
    fun answer(part: AccountPart, guess: Int, change: (Account, UnclearCard) -> Account): Boolean {
        val account = account()
        val card = account.unclear.firstOrNull { it.part == part && it.guess == guess } ?: return false
        keep(change(account, card))

        return true
    }

    /**
     * What the user says about something that was read.
     *
     * @return `false` if something needs the account as it is right now
     */
    @Synchronized
    fun correct(change: (Account) -> Account): Boolean {
        if (isRunning || isReading) return false
        keep(change(account()))

        return true
    }

    /** What a scan has found out about a servant, as the pages show it. @param steps empty if they are new */
    @Serializable
    data class SeenChange(val number: Int, val steps: List<Step>) {
        /** @param kind a name of [ServantChange.Kind] */
        @Serializable
        data class Step(val kind: String, val before: String, val now: String)
    }

    private val changesFile get() = File(book.folder, "changes.json")

    /** Who is new or has grown, until the user has seen it */
    @get:Synchronized
    val seenChanges
        get() = try {
            changesFile.takeIf { it.isFile }?.let { Json.decodeFromString<List<SeenChange>>(it.readText()) }.orEmpty()
        } catch (e: IllegalArgumentException) {
            Timber.w(e, "The changes are from another version of the app")
            emptyList()
        }

    /** Together with those of before that nobody has seen yet, as a scan that was stopped goes on with the next one */
    @Synchronized
    fun keepChanges(new: List<ServantChange>) {
        val all = seenChanges.associateBy { it.number }.toMutableMap()
        for (change in new) {
            val number = change.now.number
            val steps = change.steps.map { (kind, before, now) -> SeenChange.Step(kind.name, before, now) }
            val old = all[number]
            all[number] = when {
                change.before == null || old?.steps?.isEmpty() == true -> SeenChange(number, emptyList())
                old == null -> SeenChange(number, steps)
                else -> SeenChange(number, joined(old.steps, steps))
            }
        }
        try {
            changesFile.writeText(Json.encodeToString(all.values.toList()))
        } catch (e: IOException) {
            // The account itself is saved already
            Timber.w(e, "Can't keep what has changed")
        }
        changes++
    }

    /** From what it was first to what it is now */
    private fun joined(old: List<SeenChange.Step>, new: List<SeenChange.Step>) =
        ServantChange.Kind.entries.mapNotNull { kind ->
            val first = old.find { it.kind == kind.name }
            val last = new.find { it.kind == kind.name }
            last?.copy(before = first?.before ?: last.before) ?: first
        }

    @Synchronized
    fun forgetChanges() {
        changesFile.delete()
    }

    private fun keep(account: Account) {
        val new = looks.save(account)
        write(if (new.isStrongerThan(account())) new.copy(isPartyOutdated = true) else new)
        looks.tidy(new)
        if (new.unclear.isEmpty()) {
            NotificationManagerCompat.from(context).cancel(LaplaceTalk.UNCLEAR_CARDS)
        }
        changes++
    }

    /** It says nothing about what the account has, so that a recommended party stays right. */
    @Synchronized
    override fun setPartyLimit(limit: Int) {
        val account = account()
        // Neither this nor the small things below are worth a new file in the place of one that can't be read
        if (account.partyLimit != limit && !isUnreadable(file)) write(account.copy(partyLimit = limit))
    }

    @Synchronized
    override fun setStoryParty(number: Int, members: List<PartyMember>) {
        // Without a file, there is no account that they could be from
        val account = parse(file) ?: return
        val new = account.withStoryParty(number, members)
        if (new != account) write(new)
    }

    @Synchronized
    override fun setOwnParty(number: Int, party: SeenParty) {
        val account = parse(file) ?: return
        if (account.ownParties[number] != party) {
            write(account.copy(ownParties = account.ownParties + (number to party)))
        }
    }

    @Synchronized
    override fun setMysticCodes(keys: List<String>) {
        val account = parse(file) ?: return
        if (account.mysticCodes != keys) write(account.copy(mysticCodes = keys))
    }

    @Synchronized
    override fun setChapterDone(chapter: String, number: String) {
        // Without a file, there is no account that it could be of
        val account = parse(file) ?: return
        if (account.doneChapters[chapter] != number) {
            write(account.copy(doneChapters = account.doneChapters + (chapter to number)))
        }
    }

    private fun write(account: Account, file: File = this.file) {
        // Nobody may see half of it, also not if the app ends right now
        val part = File(file.parentFile, "account.part")
        part.outputStream().use {
            it.write(account.toJson().toByteArray())
            // Otherwise an empty file could have the name already when the phone loses its power
            it.fd.sync()
        }
        if (isUnreadable(file)) keepAside(file)
        if (!part.renameTo(file)) throw IOException("Can't save the account")
    }

    /** Beside the new one and those that were kept before, because another version of the app may be able to read it */
    private fun keepAside(file: File) {
        val folder = file.parentFile!!
        val kept = generateSequence(1) { it + 1 }.map { File(folder, "account.unreadable-$it.json") }
            .first { !it.exists() }
        if (!file.renameTo(kept)) throw IOException("Can't keep the account that can't be read")
        Timber.w("The account that can't be read is in ${kept.name} now")
        if (told.remove(folder)) return
        try {
            untold(folder).createNewFile()
        } catch (e: IOException) {
            // The new account still has to be saved
            Timber.w(e, "Nobody will hear of ${kept.name}")
        }
    }

    // -- several accounts -------------------------------------------------------------------------

    /**
     * @param readAt when it was read last, in seconds. `null` if never
     * @param isUnreadable whether there is a file that this version of the app can't read
     */
    data class Entry(
        val id: Int,
        val name: String,
        val servants: Int,
        val readAt: Long?,
        val isUnreadable: Boolean = false,
    )

    val chosen get() = book.chosen
    val hasOthers get() = book.accounts.size > 1

    /** Large accounts take a while to read, and the pages ask often */
    private val counts = mutableMapOf<Int, Pair<List<Long>, Entry>>()

    @get:Synchronized
    val entries
        get() = book.accounts.map { (id, name) ->
            val file = File(book.folder(id), FILE)
            val state = listOf(file.lastModified(), file.length())
            val (_, entry) = counts[id]?.takeIf { it.first == state } ?: run {
                val known = parse(file)
                val account = known ?: Account()
                state to Entry(
                    id,
                    name,
                    account.servants.size,
                    account.readAt.values.maxOrNull(),
                    isUnreadable = known == null && file.isFile,
                )
            }.also { counts[id] = it }

            entry.copy(name = name)
        }

    /** @return `false` if something needs the account of before right now */
    fun choose(id: Int) = switch { book.choose(id) }

    fun add(name: String) = switch { book.add(name) }

    fun delete(id: Int) = switch { book.delete(id) }

    @Synchronized
    fun rename(id: Int, name: String) = book.rename(id, name)

    /** So that finished chapters are looked at again */
    fun forgetProgress(id: Int) = switch {
        val file = File(book.folder(id), FILE)
        parse(file)?.let { write(it.copy(doneChapters = emptyMap()), file) }
    }

    @Synchronized
    private fun switch(change: () -> Unit): Boolean {
        if (isRunning || isReading) return false
        val before = chosen.id
        change()
        if (chosen.id != before) {
            isAsked = false
            NotificationManagerCompat.from(context).cancel(LaplaceTalk.UNCLEAR_CARDS)
            changes++
        }

        return true
    }

    /** @param name as in the [catalog]. @return `null` if there is no such picture */
    fun portrait(name: String) = "account/pictures/$name.webp".let { picture(it) ?: picture("${GameParts.JAPAN}/$it") }

    fun item(key: String) = picture("Kr/items/$key.png") ?: picture("Jp/items/$key.png")

    /** @param name as in [UnclearCard.picture] */
    fun look(name: String) = looks.read(name)

    private fun picture(path: String) = try {
        data.read(path)
    } catch (e: IOException) {
        Timber.d(e, "No picture $path")
        null
    }

    companion object {
        const val FILE = "account.json"
    }
}
