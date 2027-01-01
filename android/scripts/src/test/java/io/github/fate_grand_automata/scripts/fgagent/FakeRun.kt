package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.modules.ConnectionRetry
import io.github.lib_automata.Location
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.assertFailsWith

/**
 * A game for the runs of the model, from the menus over the support list and the battle to the results. The run itself is the one
 * of the app. What it finds in the menus is up to the test, which uses [go] for that.
 *
 * @param setup of every battle
 */
internal class FakeRun(first: At, private val setup: BattleSetup = BattleSetup(listOf("2", "17", "37"))) {
    enum class At(vararg val images: Images) {
        Menu(Images.Menu),
        Supports,
        Party,
        Battle,
        Defeat(Images.Withdraw),
        Results(Images.Result),
        Drops(Images.MatRewards),
        RankUp(Images.RankUp),
        FriendRequest(Images.SupportExtra),
        Repeat(Images.Repeat),
        OutOfAp(Images.Stamina),
        Full(Images.InventoryFull),
        Scene(Images.StorySkip),
        Offline(Images.Retry),
        OfflineResults(Images.Result, Images.Retry),
        OfflineDefeat(Images.Withdraw, Images.Retry),
        Unknown,
    }

    var at = first
        private set
    val seen = mutableListOf(first)

    /** Where, and on which screen */
    val taps = mutableListOf<Pair<At, Location>>()

    /** What comes after the attack of the n-th battle, from 1. Each tap leads to the next one of them. */
    var after: (battle: Int) -> List<At> = { listOf(At.Results, At.Drops, At.Menu) }

    /** What a tap does. As it is, the game goes on with [after]. */
    var onTap: (Location) -> Unit = { goOn() }

    /** What comes after a support was picked */
    var afterSupport = At.Battle
    var attacks = 0
        private set

    private val coming = ArrayDeque<At>()
    private val battle = FakeBattle(size = 3)
    val screens = FakeScreens().also { screens ->
        screens.shown = { at.images.toSet() }
        screens.onTap = {
            taps += at to it
            onTap(it)
        }
    }

    fun go(to: At) {
        at = to
        seen += to
    }

    fun goOn() = go(coming.removeFirst())

    val questStart = mockk<QuestStart> {
        every { isSupportList() } answers { at == At.Supports }
        every { isParty() } answers { at == At.Party }
        every { support } returns null
        every { pickSupport() } answers {
            go(afterSupport)
            true
        }
        every { start(any()) } returns null
    }

    val models = FakeModels()
    val parts = AiParts(
        files = mockk {
            every { checkAccount() } returns Unit
            every { setup() } returns setup
            every { tables } returns TABLES
            every { faces } returns mockk()
            every { storyBattles } returns emptyList()
        },
        models = CheckedModels(models),
        game = mockk(relaxUnitFun = true) {
            every { look() } answers { battle.look() }
            every { members() } answers { battle.members() }
            every { atk() } answers { battle.atk() }
            every { isSameWave() } returns true
            every { smallHand() } answers { battle.smallHand() }
            every { openCards() } answers { battle.openCards() }
            every { readyNps() } returns emptySet()
            every { buffIcons() } returns null
            every { attack(any()) } answers {
                battle.attack(firstArg())
                coming.clear()
                coming += after(++attacks)
                goOn()
            }
        },
        caster = mockk { every { isIdle() } answers { at == At.Battle } },
        questStart = questStart,
        party = mockk { every { inBattle(any(), any()) } returns setup },
        connectionRetry = ConnectionRetry(screens),
        button = mockk(relaxed = true),
        windows = mockk {
            every { close() } returns false
            every { leaveMenu() } returns false
        },
        loading = mockk { every { isShown() } returns false },
        battles = mockk { every { finder(any(), any()) } answers { StoryFinder(firstArg()) } },
    )

    /** How [run] ends. A mistake of ours is none of the ways. */
    fun end(run: AiScript) = assertFailsWith<AiScript.ExitException> { run.script() }
        .also { if (it.reason is ExitReason.Unexpected) throw it }

    private companion object {
        val TABLES = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    }
}
