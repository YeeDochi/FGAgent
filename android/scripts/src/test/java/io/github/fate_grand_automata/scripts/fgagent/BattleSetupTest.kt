package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantInfo
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals
import kotlin.test.assertNull

class BattleSetupTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())

    private fun plan(json: String) = BattlePlan(BattleSetup.parse(json), tables)

    /** Emiya has upgrades for all of his skills and for his Noble Phantasm. It was read from the account, and then nobody asked for it. */
    @Test
    fun `a battle has the skills that the servant of the account has`() {
        fun member(details: ServantDetails?): BattlePlan.Member {
            val levels = Account(listOf(OwnedServant(11, 80, 80, details = details))).levels(11)!!
            val setup = BattleSetup(listOf("2", "11")).with(cards("2", "11"), mapOf(1 to levels), tables)

            return BattlePlan(BattleSetup.parse(setup.toJson()), tables).members[1]
        }

        fun ServantInfo.numbers() = skills.map { it.features(10, emptySet()).toList() } to nps.map { it.damageMult(1) }
        val new = member(ServantDetails(skillUpgrades = listOf(0, 0, 0), npUpgrades = 0)).servant.numbers()
        val done = member(ServantDetails(skillUpgrades = listOf(1, 1, 2), npUpgrades = 1)).servant.numbers()
        for (skill in 0..2) assertNotEquals(new.first[skill], done.first[skill], "$skill")
        assertNotEquals(new.second, done.second)

        // Nobody has read them: as many as Korea has
        val korean = tables.find("11")!!.numbers()
        assertEquals(korean, done)
        assertEquals(korean, member(null).servant.numbers())
        assertEquals(korean, member(ServantDetails(unread = setOf(AccountValue.RankUps))).servant.numbers())
    }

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

    /** Another player's servant is another one in almost every battle. */
    @Test
    fun aSupportWhoIsNotCertainIsNotTheOneFromBefore() {
        val seen = setup.with(cards("11", null, BattlePlan.UNKNOWN), emptyMap(), tables)

        assertEquals(listOf("11", "3", "?"), seen.party)
        assertEquals(listOf(5, 1, 1), seen.npLevels)
        assertEquals(setup.choiceSkills, seen.choiceSkills)
    }

    @Test
    fun aSupportInABattleThatWasGoingOn() {
        val party = BattleSetup(
            listOf("351", "47", "314", "7", "20", "16"),
            npLevels = listOf(1, 2, 3, 4, 5, 1),
            ces = listOf("", "kaleidoscope", "black_grail"),
            mysticCode = "chaldea",
        )
        fun front(vararg servants: String?, support: Int? = 2) = party.withFront(servants.toList(), tables, support)

        // All others stay as they were, with all that is known about them
        val unknown = front("351", "47", null)!!
        assertEquals(listOf("351", "47", "?", "7", "20", "16"), unknown.party)
        assertEquals(listOf(1, 2, 1, 4, 5, 1), unknown.npLevels)
        assertEquals(listOf("", "kaleidoscope", "", "", "", ""), unknown.ces)
        assertEquals("chaldea", unknown.mysticCode)
        assertEquals(emptyList(), BattlePlan(unknown, tables).members[2].servant.skills)

        assertEquals(listOf("351", "47", "297", "7", "20", "16"), front("351", "47", "297")!!.party)
        assertEquals(party.party, front("351", "47", "314")!!.party)
        assertEquals(3, front("351", "47", "314")!!.npLevels[2])
        // One has fallen, and another one isn't certain
        assertEquals(listOf("7", "47", "?", "351", "20", "16"), front("7", null, null)!!.party)
        // It is another party if somebody else is different
        assertNull(front("2", "47", null))
        // Without a support in front, it is as before
        assertEquals(party.party, front("351", "47", null, support = null)!!.party)
    }

    @Test
    fun whoASupportIsThatDoesNotLookLikeAnybody() {
        val party = BattleSetup(listOf("351", "47", "314"))
        fun support(name: String?, closest: String, last: BattleSetup? = party, picked: String? = null) =
            PartyFinder.names(
                listOf(
                    PartyFinder.InFront("351", "351", isSupport = false),
                    PartyFinder.InFront(null, "2", isSupport = false),
                    PartyFinder.InFront(name, closest, isSupport = true),
                ),
                last,
                picked?.let(tables::find),
                tables,
            )

        assertEquals(listOf("351", null, "297"), support("297", "297"))
        // Ashiya Douman in a costume was most like Henry Jekyll, and the friend of the last battle was somebody else
        assertEquals(listOf("351", null, null), support(null, "81"))
        assertEquals(listOf("351", null, "314"), support(null, "314"))
        assertEquals(listOf("351", null, null), support(null, "314", last = null))
        // The app has chosen them itself
        assertEquals(listOf("351", null, "1001000"), support(null, "81", picked = "297"))
    }

    @Test
    fun appendSkillsStayWithTheirServant() {
        val party = BattleSetup(listOf("11", "3", "2"), append2 = listOf(1, 2, 3), append5 = listOf(4, 5, 6))
        val seen = party.with(cards("2", "15", "11"), mapOf(1 to ServantLevels(append2 = 9, append5 = 10)), tables)

        assertEquals(listOf(3, 9, 1), seen.append2)
        assertEquals(listOf(6, 10, 4), seen.append5)
        assertEquals(seen.saved(), BattleSetup.parse(seen.toJson()))
        assertEquals(listOf(12.0, 18.0, 10.0), BattlePlan(seen, tables).members.map { it.startingNp })
        assertEquals(listOf(2, 3, 1), BattlePlan(seen, tables).members.map { it.reloads })
        // Nobody knows those of a support
        assertEquals(listOf(1, 2, 0), party.withNewSupport(listOf("11", "3", "15"), tables)!!.append2)
    }

    @Test
    fun `command codes stay with their servant`() {
        val (one, other) = listOf(0, 5, 5, 0, 7) to listOf(1, 1, 2, 3, 4)
        val party = BattleSetup(listOf("11", "3", "2"), codes = listOf(emptyList(), one, one))
        val seen = party.with(cards("2", "15", "11"), mapOf(1 to ServantLevels(codes = other)), tables)

        assertEquals(listOf(one, other, emptyList()), seen.codes)
        assertEquals(seen.saved(), BattleSetup.parse(seen.toJson()))
        // Nobody knows those of a support
        assertEquals(emptyList(), party.withNewSupport(listOf("11", "3", "15"), tables)!!.codes[2])
    }

    @Test
    fun `level, HP and ATK are only those that were just seen`() {
        val party =
            BattleSetup(listOf("11", "3", "2"), levels = listOf(1, 2, 3), hp = listOf(4, 5, 6), atk = listOf(7, 8, 9))
        val seen = party.with(cards("2", "3", "11"), mapOf(1 to ServantLevels(level = 90, hp = 14_175)), tables)

        // A servant can have another Craft Essence than last time
        assertEquals(listOf(0, 90, 0), seen.levels)
        assertEquals(listOf(0, 14_175, 0), seen.hp)
        assertEquals(listOf(0, 0, 0), seen.atk)
        assertEquals(
            seen.saved(),
            BattleSetup.parse(seen.toJson()),
        )
        assertEquals(listOf(null, 90, null), BattlePlan(seen, tables).members.map { it.level })
        assertEquals(listOf(null, 14_175, null), BattlePlan(seen, tables).members.map { it.hp })

        // In the same battle they move with their servant. Nobody knows those of a new support
        val moved = party.withFront(listOf("2", "3", "11"), tables)!!
        assertEquals(
            listOf(listOf(3, 2, 1), listOf(6, 5, 4), listOf(9, 8, 7)),
            listOf(moved.levels, moved.hp, moved.atk),
        )
        assertEquals(listOf(1, 2, 0), party.withNewSupport(listOf("11", "3", "15"), tables)!!.levels)

        // Another player can bring the same servant with other values
        val six = party.copy(party = List(5) { "2" }, levels = listOf(1, 2, 3, 4, 5), hp = listOf(1, 2, 3, 4, 5))
        assertEquals(listOf(1, 0, 3, 4, 5), six.withoutNumbersOfSupport(1).levels)
        assertEquals(listOf(1, 2, 3, 0, 0), six.withoutNumbersOfSupport(null).hp)
    }

    @Test
    fun `the code on a card is only known if it does not matter which one of its color it is`() {
        // Quick, Arts, Arts, Buster, Buster
        val party = BattleSetup(listOf("2", "3", "11"), codes = listOf(listOf(8, 5, 5, 0, 7), List(5) { 0 }))
        val (mixed, none, unread) = BattlePlan(party, tables).members
        fun codes(member: BattlePlan.Member) =
            listOf(CardTypeEnum.Quick, CardTypeEnum.Arts, CardTypeEnum.Buster).map(member::codeOn)

        assertEquals(listOf(8, 5, null), codes(mixed))
        assertEquals(listOf<Int?>(0, 0, 0), codes(none))
        assertEquals(listOf(null, null, null), codes(unread))
    }

    @Test
    fun aSetupIsNotNeeded() {
        val seen = BattleSetup(emptyList()).with(cards("mash_base", "351"), emptyMap(), tables)

        assertEquals(listOf("mash_base", "351"), seen.party)
        assertEquals(seen.saved(), BattleSetup.parse(seen.toJson()))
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
    fun aRepeatedQuestWithAnotherSupport() {
        val party = BattleSetup(
            listOf("mash_base", "351", "38", "12"),
            npLevels = listOf(1, 2, 3, 4),
            skillLevels = List(4) { listOf(1, 2, 3) },
            ces = listOf("", "kaleidoscope", "black_grail", ""),
            mysticCode = "chaldea",
        )

        val seen = party.withNewSupport(listOf("mash", null, "2"), tables)!!

        assertEquals(listOf("mash_base", "351", "2", "12"), seen.party)
        assertEquals(listOf(1, 2, 1, 4), seen.npLevels)
        assertEquals(listOf(10, 10, 10), seen.skillLevels[2])
        assertEquals(listOf("", "kaleidoscope", "", ""), seen.ces)
        assertEquals("chaldea", seen.mysticCode)
        // Two are different, so it is another party
        assertNull(party.withNewSupport(listOf("mash", "15", "2"), tables))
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

    /** Without what is only good for one run */
    private fun BattleSetup.saved() = copy(levels = emptyList(), hp = emptyList(), atk = emptyList())

    @Test
    fun `the numbers of a support are gone with them`() {
        val run = PartyOfRun()
        val party = BattleSetup(List(4) { "2" }, levels = listOf(1, 2, 3, 4), hp = List(4) { 9 }, atk = List(4) { 9 })
        run.see(party)
        assertEquals(party, run.known(party, 1))

        run.onNewSupport()
        assertEquals(listOf(1, 0, 3, 4), run.known(party, 1).levels)
        // Still so in the next battle, whoever has it started
        assertEquals(listOf(9, 0, 9, 9), run.known(party, 1).atk)

        run.see(party)
        assertEquals(party, run.known(party, 1))
    }
}
