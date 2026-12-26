package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull

class BattleSetupTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())

    private fun plan(json: String) = BattlePlan(BattleSetup.parse(json), tables)

    @Test
    fun readsTheConfigOfTheHarness() {
        val plan = plan(
            """
            {
              "_comment": "Copy to harness_config.json",
              "server": "Kr",
              "party": ["artoria", "zhuge_liang", "428", "altria_caster", "Mash Kyrielight"],
              "np_levels": [5, 1, 2],
              "skill_levels": [[1, 6, 10]],
              "ces": ["kaleidoscope_mlb", ""],
              "mystic_code": "combat_uniform",
              "waves": [[{"name": "Moriarty", "class_name": "archer", "max_hp": 218960, "break_bars": [177905], "np_aoe": true}]],
              "bridge": {"enabled": true, "url": "http://127.0.0.1:8765"},
              "delays": {"multiplier": 1.0},
              "choice_skills": {"428": {"s1": 2}}
            }
            """,
        )
        val (artoria, zhugeLiang, vanGogh, castoria) = plan.members

        assertEquals(listOf(2, 37, 428, 284, 1), plan.members.map { it.servant.collectionNo })
        assertEquals(listOf(5, 1, 2, 1, 1), plan.members.map { it.npLevel })
        assertEquals(listOf(1, 6, 10), artoria.skillLevels)
        assertEquals(listOf(10, 10, 10), castoria.skillLevels)
        assertEquals(100.0, artoria.craftEssence?.np)
        assertNull(zhugeLiang.craftEssence)
        assertEquals(mapOf(0 to SkillChoice(SkillChoice.Kind.choice3, 2)), vanGogh.choices)
        assertEquals(listOf(177905), plan.setup.waves[0][0].breakBars)
        assertEquals(3, plan.setup.waves[0][0].maxCharge)
    }

    @Test
    fun onlyThePartyIsNeeded() {
        val plan = plan("""{"party": ["2"]}""")

        assertNull(plan.mysticCode)
        assertEquals(50, plan.setup.maxTurns)
    }

    @Test
    fun knownChoicesCanBeTurnedOff() {
        assertEquals(setOf(2), plan("""{"party": ["11"]}""").members[0].choices.keys)
        assertEquals(
            emptySet(),
            plan("""{"party": ["11"], "choice_skills": {"11": {"s3": {"kind": "none"}}}}""").members[0].choices.keys,
        )
    }

    private val setup = BattleSetup.parse(
        """
        {
          "party": ["11", "3", "2"],
          "np_levels": [5, 1, 2],
          "skill_levels": [[1, 6, 10], [4, 4, 4]],
          "ces": ["kaleidoscope_mlb", "", "kaleidoscope"],
          "choice_skills": {"11": {"s3": 0}}
        }
        """,
    )

    private fun cards(
        vararg servants: String?,
        ces: List<String?> = servants.map {
            null
        },
        mysticCode: String? = null,
    ) = PartyCards(servants.zip(ces) { servant, ce -> PartyCards.Member(servant, ce) }, mysticCode)

    @Test
    fun theScreenShowsAnotherParty() {
        val seen = setup.with(
            cards(
                "15",
                "2",
                "3",
                null,
                ces = listOf(null, "kaleidoscope", null, "black_grail"),
                mysticCode = "chaldea",
            ),
            mapOf(0 to ServantLevels(listOf(10, 9, 8), 3), 2 to ServantLevels(np = 4)),
            tables,
        )

        assertEquals(listOf("15", "2", "3", "?"), seen.party)
        assertEquals(listOf(3, 2, 4, 1), seen.npLevels)
        assertEquals(
            listOf(listOf(10, 9, 8), listOf(10, 10, 10), listOf(4, 4, 4), listOf(10, 10, 10)),
            seen.skillLevels,
        )
        assertEquals(listOf("", "kaleidoscope", "", "black_grail"), seen.ces)
        assertEquals("chaldea", seen.mysticCode)
        assertEquals(emptyMap(), seen.choiceSkills)
        assertEquals(listOf(15, 2, 3, 0), BattlePlan(seen, tables).members.map { it.servant.collectionNo })
    }

    @Test
    fun theScreenShowsTheSameParty() {
        val seen = setup.with(cards("11", null, "2"), mapOf(1 to ServantLevels(listOf(2, 2, 2), 1)), tables)

        // Nobody else can be in the place where it isn't certain
        assertEquals(setup.party, seen.party)
        assertEquals(setup.choiceSkills, seen.choiceSkills)
        assertEquals(listOf(2, 2, 2), seen.skillLevels[1])
        assertEquals(listOf("", "", ""), seen.ces)
    }

    @Test
    fun aSetupIsNotNeeded() {
        val seen = BattleSetup(emptyList()).with(cards("mash_base", "351"), emptyMap(), tables)

        assertEquals(listOf("mash_base", "351"), seen.party)
        assertEquals(seen, BattleSetup.parse(seen.toJson()))
    }

    @Test
    fun theFrontOfABattleThatWasGoingOn() {
        val party = BattleSetup(listOf("mash_base", "351", "38", "12", "2"), npLevels = listOf(1, 2, 3, 4, 5))
        fun front(vararg servants: String?) =
            party.withFront(servants.toList(), tables)?.let { it.party zip it.npLevels }

        assertEquals(party.party zip party.npLevels, front(null, null, null))
        assertEquals(party.party zip party.npLevels, front("mash", "351", null))
        // The second one has fallen, and it isn't certain who is in the third place
        assertEquals(
            listOf("mash_base" to 1, "12" to 4, "38" to 3, "351" to 2, "2" to 5),
            front("mash_base", "12", null),
        )
        assertNull(front("mash_base", "15", null))
    }

    @Test
    fun aServantWithoutDataFightsWithoutSkills() {
        val (unknown, new) = plan("""{"party": ["?", "9999"], "skill_levels": [[1, 1, 1]]}""").members

        assertEquals(listOf("?", "9999"), listOf(unknown.servant.name, new.servant.name))
        assertEquals(emptyList(), new.servant.skills)
    }

    @Test
    fun saysWhatIsWrong() {
        for ((json, message) in listOf(
            """{""" to "can't be read",
            """{"waves": []}""" to "party",
            """{"party": []}""" to "1 to 6",
            """{"party": ["nobody"]}""" to "'nobody'",
            """{"party": ["2"], "ces": ["nothing"]}""" to "'nothing'",
            """{"party": ["2"], "mystic_code": "pajamas"}""" to "'pajamas'",
            """{"party": ["2"], "waves": [[]]}""" to "1 to 3",
            """{"party": ["2"], "choice_skills": {"artoria": {"s1": 0}}}""" to "'artoria' is not in the party",
            """{"party": ["11"], "choice_skills": {"11": {"s4": 0}}}""" to "'s4'",
            """{"party": ["11"], "choice_skills": {"11": {"s3": 2}}}""" to "has no option 2",
            """{"party": ["11"], "choice_skills": {"11": {"s1": 0}}}""" to "not a known skill",
        )) {
            assertContains(assertFailsWith<BattleSetupException>(json) { plan(json) }.message!!, message)
        }
    }
}
