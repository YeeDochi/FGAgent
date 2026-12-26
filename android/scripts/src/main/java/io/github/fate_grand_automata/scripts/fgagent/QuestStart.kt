package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.entrypoints.isInSupport
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * The screens between choosing a quest and its battle: picks a support, reads the party and starts. If the next battle of the
 * story is known, the party model chooses both the support and the party.
 */
@ScriptScope
class QuestStart @Inject constructor(
    api: IFgoAutomataApi,
    private val hud: BattleHudReader,
    private val list: LiveSupportList,
    private val files: AiFiles,
    private val finder: PartyFinder,
    private val parties: StoryParties,
    private val accounts: AccountFiles,
) : IFgoAutomataApi by api {
    /** Picked for the quest that is about to start */
    private var support: Support? = null

    fun isSupportList() = isInSupport()

    fun isParty() = startButtons.map { images[it] } in locations.startQuestRegion

    /** After a scene that comes before the party is chosen, the button only starts the battle. There is only a Korean sample. */
    private val startButtons
        get() = listOf(Images.StartQuest, Images.StartQuestSmall) +
            listOfNotNull(Images.StartBattle.takeIf { prefs.gameServer is GameServer.Kr })

    /** @return `false` if there is nobody to pick */
    fun pickSupport(): Boolean {
        repeat(REFRESHES + 1) { i ->
            if (i > 0) list.refresh()

            val picked = SupportPicker(list, parties.chooser()).pick()
            support = picked
            if (picked != null) {
                log("Support: $picked")
                picked.place.click()
                waitWhile { isSupportList() }
                return true
            }
            if (list.open(SupportClass.All)) {
                log("No support can be read, so this takes the first one")
                locations.support.firstSupportClick.click()
                waitWhile { isSupportList() }
                return true
            }
        }

        return false
    }

    /** @return [setup] with the party that the party screen shows */
    fun start(setup: BattleSetup): BattleSetup {
        parties.put()
        val seen = readParty(setup)
        log(
            "Party: ${seen.party.joinToString {
                files.tables.find(it)?.name ?: it
            }}, Craft Essences: ${seen.ces.joinToString { it.ifEmpty { "-" } }}, " +
                "Mystic Code: ${seen.mysticCode.ifEmpty { "-" }}",
        )
        log(
            "Levels: ${seen.party.indices.joinToString {
                "${seen.skillLevels[it].joinToString("/")} NP ${seen.npLevels[it]}"
            }}",
        )
        files.remember(seen)

        locations.menuStartQuestClick.click()
        waitWhile { isParty() }

        return seen
    }

    private fun readParty(setup: BattleSetup): BattleSetup {
        val picked = support?.servant
        support = null
        val levels = mutableMapOf<Int, ServantLevels>()
        var member: Int? = null
        var cards: PartyCards? = null
        for (i in 0 until LOOKS) {
            // The bars show something else every two seconds. The waits differ, in case one of them has the same rhythm.
            if (i > 0) (if (i % 2 == 0) BETWEEN_LOOKS / 2 else BETWEEN_LOOKS).wait()

            val screen = hud.screenshot()
            val party = finder.partyScreen.read(screen, locations.scriptArea.center.x)
            member = member ?: party.supportMember
            party.memberLevels.forEach { (i, seen) -> levels[i] = seen.orElse(levels[i]) }
            // Looking for somebody new takes a while, and the screen may have been moving
            if (i < CARD_LOOKS && cards?.members.orEmpty().none { it.servant != null }) {
                cards = finder.onPartyScreen(screen, party.places).orElse(cards)
            }
            if (party.places.isNotEmpty() && party.places.indices.all { levels[it]?.isComplete == true }) break
        }

        val seen = cards ?: PartyCards(emptyList(), null)
        val members = seen.members.mapIndexed { i, it ->
            // Their portrait in the support list was smaller, but nobody else can be here
            if (i == member && picked != null) it.copy(servant = it.servant ?: picked.id.toString()) else it
        }

        if (member != null) {
            for (i in members.indices - member) {
                val own = ownLevels(members[i]) ?: continue
                levels[i] = levels[i]?.orElse(own) ?: own
            }
        }

        return setup.with(seen.copy(members = members), levels, files.tables)
    }

    /** For bars that were never there to read: a new account doesn't have level 10 anywhere. */
    private fun ownLevels(member: PartyCards.Member) =
        member.servant?.let(files.tables::find)?.let { accounts.account().levels(it.collectionNo) }

    /** So that the next tap doesn't land on a screen that is about to close */
    private fun waitWhile(isShown: () -> Boolean) {
        1.seconds.wait()
        val start = TimeSource.Monotonic.markNow()
        while (start.elapsedNow() < CLOSING_TIMEOUT && useSameSnapIn { isShown() }) 300.milliseconds.wait()
    }

    private fun log(text: String) = messages.log(ScriptLog.FgAgent(text))

    private companion object {
        /** How often to ask for other supports if there are none */
        const val REFRESHES = 3
        const val LOOKS = 5
        const val CARD_LOOKS = 2
        val BETWEEN_LOOKS = 1100.milliseconds
        val CLOSING_TIMEOUT = 10.seconds
    }
}
