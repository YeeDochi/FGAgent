package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import timber.log.Timber
import java.io.File
import java.io.IOException
import javax.inject.Inject
import javax.inject.Singleton

/** The account is only for the app itself, so nobody else can read it. */
@Singleton
class AndroidAccountFiles @Inject constructor(@param:ApplicationContext private val context: Context) : AccountFiles {
    private val file get() = File(context.filesDir, "account.json")

    override val catalog by lazy { Catalog.parse(asset("account/catalog.json").decodeToString()) }

    // Large, and only needed while the account is read
    override val craftEssenceFaces get() = FaceBook(asset("faces/ces.bin"))
    override val materialFaces get() = FaceBook(asset("faces/materials.bin"))

    @Volatile
    override var scan = AccountScan.Everything

    /** Whether the user has already chosen [scan] on the pages of the app */
    @Volatile
    var isAsked = false
        private set

    /** Whether the account is being read right now */
    @Volatile
    var isReading = false

    /** Grows with every part that is read, and when the account is deleted */
    @Volatile
    var changes = 0
        private set

    val exists get() = file.isFile

    fun ask(scan: AccountScan) {
        this.scan = scan
        isAsked = true
    }

    @Synchronized
    override fun account(): Account = try {
        file.takeIf { it.isFile }?.let { Account.parse(it.readText()) }
    } catch (e: IllegalArgumentException) {
        Timber.w(e, "The account is from another version of the app")
        null
    } ?: Account()

    @Synchronized
    override fun save(account: Account) {
        isAsked = false
        write(account)
        changes++
    }

    /** It says nothing about what the account has, so that a recommended party stays right. */
    @Synchronized
    override fun setPartyLimit(limit: Int) {
        val account = account()
        if (account.partyLimit != limit) write(account.copy(partyLimit = limit))
    }

    @Synchronized
    override fun setStoryParty(members: List<PartyMember>) {
        val account = account()
        // Without a file, there is no account that they could be from
        if (exists && account.storyParty != members) write(account.copy(storyParty = members))
    }

    private fun write(account: Account) {
        // Nobody may see half of it, also not if the app ends right now
        val part = File(context.filesDir, "account.part")
        part.writeText(account.toJson())
        if (!part.renameTo(file)) throw IOException("Can't save the account")
    }

    @Synchronized
    fun delete() {
        file.delete()
        changes++
    }

    /** @param name as in the [catalog]. @return `null` if there is no such picture */
    fun portrait(name: String) = picture("account/pictures/$name.webp")

    fun item(key: String) = picture("Kr/items/$key.png")

    private fun picture(path: String) = try {
        asset(path)
    } catch (e: IOException) {
        Timber.d(e, "No picture $path")
        null
    }

    private fun asset(path: String) = context.assets.open(path).use { it.readBytes() }
}
