package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.isInSupport
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.AppleWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.MissionReader
import io.github.fate_grand_automata.scripts.fgagent.account.MissionRewards
import io.github.fate_grand_automata.scripts.fgagent.account.MissionWalk
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Side
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.account.tap
import io.github.fate_grand_automata.scripts.prefs.IAppleAllowance
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/** What runs through quests need besides the battles: apples, the way back after a defeat, and the rewards in the end */
@ScriptScope
class QuestHelp @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val scanner: AccountScanner,
) : HarnessApi by api {
    private val withdrawal by lazy {
        WithdrawWalk(
            screen,
            images[Images.Withdraw].pixels(),
            // There is no such picture for the others
            if (MenuFont.isKnown(prefs.gameServer)) pictures[Marks.WithdrawQuestion].pixels() else null,
        ) { useSameSnapIn { isLeft() } }
    }
    private val refill by lazy {
        AppleWalk(screen, pictures.folder("apples").pixels(), okButtons()) { useSameSnapIn { isOutOfAp() } }
    }

    /** How many apples were eaten */
    var apples = 0
        private set

    /** From the missions. `null` if nobody looked for any */
    var rewards: MissionRewards? = null
        private set

    /** After a defeat, to the menus */
    fun withdraw() = withdrawal.leave()

    /**
     * @param allowance how many may still be eaten. The story has its own
     * @return `false` if nothing more may be eaten, or if the account has none of it
     */
    fun eat(allowance: IAppleAllowance = prefs.freeQuestApples): Boolean {
        val allowed = AppleWalk.KINDS.filter { allowance[it] > 0 }
        val eaten = refill.eat(allowed) ?: return false
        apples++
        allowance[eaten]--
        log("Ate one apple: $eaten. ${allowed.joinToString { "$it ${allowance[it]}" }} may still be eaten")

        return true
    }

    /** Closes the window for AP without using anything. */
    fun closeRefill() {
        locations.staminaCloseClick.click()
        2.seconds.wait()
    }

    /**
     * Takes the rewards of the master missions if the player wants that. From any menu, to the Terminal.
     *
     * @param quartz how much Saint Quartz is needed next. Fragments are exchanged for what is missing, if there are enough
     */
    fun receiveRewards(quartz: Int = 0) {
        val takes = prefs.receivesMissionRewards
        if (!takes && quartz == 0) return
        val reader = MissionReader(scanner.readers.items)
        val words = TouchWords(pictures[Marks.TouchScreen].pixels())
        val visit = MissionWalk(screen, scanner.readers.menus, reader, words).visit(takes, quartz)
            ?: return log("The missions did not open")
        visit.rewards?.let {
            log("Mission rewards: $it")
            rewards = (rewards ?: MissionRewards()) + it
        }
        if (visit.exchanged > 0) log("Exchanged fragments for ${visit.exchanged} Saint Quartz")
    }

    /** Whether a quest that was tapped has opened. Or what the game shows instead: there is too little AP, or no space for new cards. */
    fun isQuestOpen() = useSameSnapIn {
        isInSupport() || isOutOfAp() || images[Images.InventoryFull] in locations.inventoryFullRegion
    }

    /** The same for a quest that may begin with a question or a scene */
    fun isQuestUnderway() = isQuestOpen() || useSameSnapIn {
        isAskedToStart() || locations.menuStorySkipRegion.exists(images[Images.StorySkip], similarity = 0.7)
    }

    /** From the party screen to the menus, if the game doesn't start the quest */
    fun leaveParty() {
        repeat(MAX_BACK) {
            // After a scene the game asks whether to stop the quest, and says that this costs no AP
            val isAsked = pictures.has(Marks.StopQuestion) &&
                useSameSnapIn { pictures[Marks.StopQuestion] in places.stopQuestionRegion }
            if (isAsked) {
                places.stopYesClick.click()
            } else {
                screen.tap(BACK)
            }
            2.seconds.wait()
            if (useSameSnapIn { isLeft() }) return
        }

        throw ScreenLostException("The way back from the party did not open")
    }

    private fun isOutOfAp() = images[Images.Stamina] in locations.staminaScreenRegion

    private fun isLeft() = images[Images.Menu] in locations.menuScreenRegion ||
        pictures[Marks.NoticeClose] in places.noticeCloseRegion

    fun log(text: String) = talk.say(text)

    companion object {
        /** The button at the top left */
        internal val BACK = Point(137, 63, Side.Left)
        private const val MAX_BACK = 5
    }
}
