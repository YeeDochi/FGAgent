package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.PartyFinder
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.lib_automata.dagger.ScriptScope
import java.util.concurrent.TimeUnit
import javax.inject.Inject

/** Reads parts of the account from the game and saves each as soon as it is complete. */
@ScriptScope
class AccountScanner @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val files: AccountFiles,
    private val aiFiles: AiFiles,
    private val button: RunButton,
    private val finder: PartyFinder,
) : HarnessApi by api {
    val readers by lazy { accountReaders(files, aiFiles, pictures, prefs.gameServer) }
    val equipment by lazy { EquipmentWalk(screen, readers.menus, finder.mysticCodes, finder::equipmentButton) }

    /**
     * Shows next to our button how far everything that [run] reads is.
     *
     * @param lists how many it reads
     */
    fun <T> showing(lists: Int, run: () -> T): T {
        button.scan = ScanReport(lists, ::say)
        try {
            return run()
        } finally {
            button.scan = null
        }
    }

    /** @param memory where the lists are kept until all of them are read */
    fun read(part: AccountPart, read: AccountWalk.() -> Account, memory: ScanMemory = ScanMemory()) {
        if (!files.values.reads(part)) return say("$part: 이 빌드에서는 읽지 않습니다")
        val report = button.scan ?: return showing(lists = 0) { read(part, read, memory) }
        val before = files.account()
        // Both servers have many of the same servants, so the cards alone may not tell
        if (!before.isOn(prefs.gameServer)) throw OtherAccountException()
        val account = AccountWalk(screen, readers, before, report, memory, files.values).read()
        val now = TimeUnit.MILLISECONDS.toSeconds(System.currentTimeMillis())

        save(account.copy(readAt = account.readAt + (part to now)))
        ask(before, account)
    }

    private fun save(account: Account) = files.save(account.copy(server = prefs.gameServer.simple))

    /** About cards that were not certain, unless the user has already heard of them */
    private fun ask(before: Account, now: Account) {
        val known = before.unclear.map { it.part to it.guess }.toSet()
        val new = now.unclear.filter { (it.part to it.guess) !in known }
        for (card in new) {
            val cards = if (card.part == AccountPart.Servants) files.catalog.servants else files.catalog.craftEssences
            say(
                "확실하지 않은 카드: ${cards[card.guess] ?: "모름"}${if (card.isKnown) "" else "?"}, ${card.level}/${card.maxLevel}",
            )
        }
        if (new.isNotEmpty()) talk.unclearCards(now.unclear.size)
    }

    /** Servants that are new or were raised, or all of them if they were never read */
    fun readChanges() {
        if (!files.account().isComplete(files.values)) return readServants()
        if (button.scan == null) return showing(AccountWalk.servantLists(files.values)) { readChanges() }

        read(AccountPart.Servants, AccountWalk::changes)
    }

    /**
     * All servants. If something is needed that only their details have, each one has to be opened anyway, and nothing else is
     * read. See [AccountWalk.details]
     *
     * @param withCopies each card of somebody who was raised several times, not only the best one
     */
    fun readServants(memory: ScanMemory = ScanMemory(), withCopies: Boolean = false) {
        if (button.scan ==
            null
        ) {
            return showing(AccountWalk.wholeLists(files.values)) { readServants(memory, withCopies) }
        }

        if (files.values.needDetails) {
            try {
                return readDetails(withCopies, memory)
            } catch (e: DetailsUnreadableException) {
                say("${e.message}. 그래서 목록으로 읽습니다. 강화 퀘스트, 포우, 각인은 그대로 둡니다")
            }
        }
        read(AccountPart.Servants, AccountWalk::servants, memory)
    }

    /**
     * Whoever was read is saved, so it goes on from there if the list gets lost. That takes a minute, and the user would do the same.
     * The walk itself makes sure that it knows the screen. It ends when nobody was read since the last time.
     */
    internal fun readDetails(withCopies: Boolean = false, memory: ScanMemory = ScanMemory()) {
        while (true) {
            val before = files.account().opened.size
            try {
                return read(AccountPart.Servants, { details(withCopies, ::save) }, memory)
            } catch (e: ScreenLostException) {
                val now = files.account().opened.size
                if (now <= before) throw e
                say("목록을 놓쳤습니다(${e.message}). 저장된 ${now}명 다음부터 이어서 읽습니다")
            }
        }
    }

    /** Which Mystic Codes the account has. Those that the model doesn't know are only in the log. */
    fun readMysticCodes() = read(AccountPart.MysticCodes, {
        val (known, others) = equipment.owned().partition(MysticCodeBook::isKnown)
        say(
            "마스터 예장: ${known.joinToString().ifEmpty { "없음" }}" +
                if (others.isEmpty()) "" else ", 모델이 모르는 것 ${others.size}개",
        )

        files.account().copy(mysticCodes = known)
    })

    private fun say(text: String) = talk.say("${AiAccount.MARK} $text")
}
