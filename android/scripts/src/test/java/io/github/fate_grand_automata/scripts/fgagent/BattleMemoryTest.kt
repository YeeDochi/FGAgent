package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.EnemyCast
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What isn't covered by the pictures of [ScreenParityTest]. */
class BattleMemoryTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val battle = FakeBattle()
    private val hand = hand("A1 B1 Q2 B3 A3")

    private fun memory(
        vararg waves: List<BattleSetup.Enemy>,
        mysticCode: String = "combat_uniform",
        story: StoryFinder? = null,
    ) = BattleMemory(
        BattlePlan(
            BattleSetup(listOf("2", "17", "37", "3", "11"), mysticCode = mysticCode, waves = waves.toList()),
            tables,
        ),
        story,
    )

    private fun BattleMemory.turn(
        wave: BattleHud.Wave? = BattleHud.Wave(1, 1),
        facts: BattleFacts = BattleFacts(),
        hud: BattleHud.() -> BattleHud = {
            this
        },
    ) = battle.look().let { view ->
        beginTurn(wave, isSameWave = true)
        see(BattleView(view.hud.hud(), view.skills, view.cardStars, facts))
        state(hand)
    }

    /** The five of the party: the front, and two in the reserve */
    @Test
    fun `what the party screen has shown`() {
        val setup = BattleSetup(
            listOf("2", "17", "37", "3", "11"),
            levels = listOf(90, 0, 100, 1, 50),
            hp = listOf(20_000, 0, 1_000, 1_854, 0),
            atk = listOf(12_101, 0, 0, 1_319, 0),
        )
        val memory = BattleMemory(BattlePlan(setup, tables), null)
        val state = memory.turn(facts = facts)
        val hp = battle.look().hud.allyHp
        val (first, second, third) = state.front.map { it!! }

        assertEquals(20_000 to 12_101, first.maxHp to first.atk)
        assertEquals(hp[0], first.hp)
        assertEquals(hp[1], second.maxHp)
        // Passive skills can give more than the party screen shows
        assertEquals(hp[2], third.maxHp)
        // What is on the battle screen counts more
        assertEquals(listOf(90, 0, 120), state.front.map { it!!.level })
        assertEquals(listOf(1, 50), state.reserve.map { it.level })
        assertEquals(listOf(1_854, 1_854, 1_319), state.reserve[0].let { listOf(it.hp, it.maxHp, it.atk) })
        assertEquals(listOf(false, true), state.reserve.map { it.isMaxHpGuess })

        // The details in the battle count more than the party screen, and stay known after an Order Change
        memory.knowAtk(mapOf(0 to 12_601, 1 to 9_876))
        memory.orderChanged(0, 0)
        val later = memory.turn(facts = facts)
        assertEquals(listOf(1_319, 9_876), later.front.take(2).map { it!!.atk })
        assertTrue(later.reserve.any { it.servant.name == state.front[0]!!.servant.name && it.atk == 12_601 })
    }

    private val facts = BattleFacts(
        allyLevels = listOf(90, null, 120),
        enemyLevels = listOf(24, null, 26),
        enemyClasses = listOf("saber", null, "rider"),
        enemiesLeft = 5,
        turn = 4,
        commandSpells = 2,
    )

    @Test
    fun `what is written on the screen`() {
        val memory = memory()
        val state = memory.turn(facts = facts)
        assertEquals(listOf(90, 0, 120), state.front.map { it!!.level })
        assertEquals(listOf(0, 0), state.reserve.map { it.level })
        assertEquals(
            listOf("saber" to 24, "unknown" to 0, "rider" to 26),
            state.enemies.map {
                it!!.className to
                    it.level
            },
        )
        assertEquals(Triple(4, 5, 2), Triple(state.turn, state.enemiesLeft, state.commandSpells))

        // Levels and classes stay, but the counters can have changed since. The turns go on from what was read
        val later = memory.turn()
        assertEquals(listOf(90, 0, 120), later.front.map { it!!.level })
        assertEquals(
            listOf("saber" to 24, "unknown" to 0, "rider" to 26),
            later.enemies.map {
                it!!.className to
                    it.level
            },
        )
        assertEquals(Triple(5, 0, 0), Triple(later.turn, later.enemiesLeft, later.commandSpells))
    }

    @Test
    fun `master skills stay off after a revival only if the game has refused them`() {
        fun after(before: BattleMemory) = memory().apply { goesOnFrom(before) }.run {
            turn()
            masterSkillUsed(0)
            List(30) { turn() }.last().masterCooldowns[0]
        }

        // The party was not recognised before
        assertEquals(0, after(memory(mysticCode = "").apply { turn() }))
        assertTrue(after(memory().apply { turn() }.apply { turnOffMasterSkills() }) > 0)
    }

    @Test
    fun `a skill that shuffles brings all cards back`() {
        fun left(mysticCode: String, use: BattleMemory.() -> Unit) = memory(mysticCode = mysticCode).run {
            turn(facts = BattleFacts(turn = 1))
            turn(facts = BattleFacts(turn = 2))
            use()
            state(hand).cardsLeft
        }

        assertEquals(5, left("mages_association") { masterSkillUsed(0) })
        assertEquals(10, left("mages_association") { masterSkillUsed(2) })
        // An Order Change, which brings somebody else in front only when it is seen
        assertEquals(5, left("combat_uniform") { masterSkillUsed(2) })
        // Six servants have such a skill as well
        assertTrue(assertNotNull(tables.find("265")).skills[1].isCardShuffle)
    }

    @Test
    fun `after a revival the servants are new, and the rest goes on`() {
        val before = memory()
        before.turn(wave = BattleHud.Wave(1, 3), facts = facts)
        before.turn(wave = BattleHud.Wave(2, 3), facts = BattleFacts(commandSpells = 2))
        before.masterSkillUsed(1)
        before.commandSpellUsed()
        val enemies = before.state(hand).enemies.map { it!!.maxHp }
        battle.enemyHp[0] = 5_000

        val after = memory().apply { goesOnFrom(before) }
        // The counter can't be read, and nobody has looked at it here yet
        after.beginTurn(null, isSameWave = false)
        after.see(battle.look().let { BattleView(it.hud, it.skills, it.cardStars, BattleFacts(commandSpells = 2)) })
        val state = after.state(hand)

        assertEquals(Triple(6, 2, 3), Triple(state.turn, state.wave, state.waves))
        assertEquals(enemies, state.enemies.map { it!!.maxHp })
        assertEquals(5_000, state.enemies[0]!!.hp)
        assertTrue(state.masterCooldowns[1] > 0)
        assertEquals(1, state.commandSpells)
        assertEquals(2, state.reserve.size)
        assertTrue(state.front.none { it!!.isMaxHpGuess })
    }

    @Test
    fun `Command Spells are not gone because one look was dark`() {
        val memory = memory()
        fun left(read: Int?) = memory.turn(facts = BattleFacts(commandSpells = read)).commandSpells
        assertEquals(listOf(2, 2, 2, 2, 0), listOf(2, 0, 2, 0, 0).map { left(it) })
    }

    @Test
    fun `a Command Spell that was used does not come back`() {
        val memory = memory()
        fun left(read: Int?) = memory.turn(facts = BattleFacts(commandSpells = read)).commandSpells
        assertEquals(3, left(3))
        memory.commandSpellUsed()

        // The strokes may still be lit, or something covers them
        assertEquals(listOf(2, 0, 2, 2, 1), listOf(3, null, 2, 1, 1).map(::left))
        memory.turnOffCommandSpells()
        assertEquals(0, left(1))
    }

    @Test
    fun `full HP are only known of those who were there at the start or for a turn`() {
        val memory = memory()
        assertEquals(listOf(false, false, false), memory.turn().front.map { it!!.isMaxHpGuess })
        assertTrue(memory.turn().reserve.all { it.isMaxHpGuess })

        // Started in the middle of a battle
        val late = memory()
        assertTrue(late.turn(wave = BattleHud.Wave(2, 3)).front.all { it!!.isMaxHpGuess })
        assertTrue(late.turn(wave = BattleHud.Wave(2, 3)).front.none { it!!.isMaxHpGuess })
    }

    @Test
    fun `what can't be true is not taken over`() {
        val memory = memory()
        memory.turn()
        val state = memory.turn(facts = BattleFacts(enemiesLeft = 2, turn = 1))

        // Three enemies stand there, and it is the second turn
        assertEquals(2 to 0, state.turn to state.enemiesLeft)
    }

    @Test
    fun `the class that is listed counts more than the icon`() {
        val listed = listOf(
            BattleSetup.Enemy(className = "beastI", maxHp = 30_000),
            BattleSetup.Enemy(maxHp = 40_000),
            BattleSetup.Enemy(maxHp = 50_000),
        )
        val state = memory(listed).turn(facts = facts)

        assertEquals(listOf("beastI", "unknown", "rider"), state.enemies.map { it!!.className })
    }

    @Test
    fun `an enemy in the place of a fallen one has a class of its own`() {
        val memory = memory(listOf(BattleSetup.Enemy(className = "saber", maxHp = 500, maxCharge = 3)))
        fun see(hp: Int?, level: Int?, name: String?) = memory.turn(
            facts = BattleFacts(enemyLevels = listOf(level, null, null), enemyClasses = listOf(name, null, null)),
        ) {
            copy(enemyHp = listOf(hp, 900, null), enemies = listOf(hp, 900, null).map(::gauge))
        }.enemies.map { it!!.className to it.level }.first()

        assertEquals("saber" to 10, see(500, 10, "rider"))
        see(null, null, null)
        // For a moment something had covered it
        assertEquals("saber" to 10, see(500, null, null))
        see(0, null, null)
        assertEquals("lancer" to 20, see(700, 20, "lancer"))
    }

    @Test
    fun `of an enemy that nobody listed only the screen knows the class`() {
        val memory = memory(listOf(BattleSetup.Enemy(className = "saber", maxHp = 30_000)))
        assertEquals(listOf("saber", "unknown", "rider"), memory.turn(facts = facts).enemies.map { it!!.className })

        // The next wave isn't listed, so what is known of the first one is only a guess
        val next = memory.turn(
            wave = BattleHud.Wave(2, 2),
            facts = facts.copy(enemyClasses = listOf("archer", null, null)),
        )
        assertEquals("archer", next.enemies.first()!!.className)
    }

    @Test
    fun `an enemy who enters does not have the level of the one before`() {
        val first = BattleSetup.Enemy(className = "caster", maxHp = 500)
        val second = BattleSetup.Enemy(className = "ruler", maxHp = 900)
        val story = StoryBattle("1/1", "Two", emptySet(), listOf(StoryBattle.Wave(mapOf(0 to first), listOf(second))))
        val memory = memory(listed, story = StoryFinder(listOf(story)))
        fun level(hp: Int, level: Int?) = memory.turn(facts = BattleFacts(enemyLevels = listOf(level, null, null))) {
            copy(enemyHp = listOf(hp, null, null), enemies = listOf(hp, null, null).map(::gauge))
        }.enemies.first()!!.let { it.className to it.level }

        assertEquals("caster" to 10, level(500, 10))
        assertEquals("ruler" to 0, level(900, null))
        assertEquals("ruler" to 30, level(900, 30))
    }

    private fun BattleHud.lastEnemy(gauge: EnemyGauge.() -> EnemyGauge) = copy(
        enemies =
        enemies.dropLast(1) + enemies.last().gauge(),
    )

    @Test
    fun enemiesThatNobodyListed() {
        val memory = memory()
        assertEquals(listOf(30_000, 40_000, 50_000), memory.turn().enemies.map { it!!.maxHp })

        battle.enemyHp[0] = 10_000
        battle.enemyHp[2] = null
        val state = memory.turn()
        assertEquals(listOf(10_000 to 30_000, 40_000 to 40_000, 0 to 50_000), state.enemies.map { it!!.hp to it.maxHp })
        // The game picks another target if the last one has fallen
        assertEquals(0, state.target)
    }

    @Test
    fun breakBars() {
        val boss = BattleSetup.Enemy(className = "saber", maxHp = 100_000, breakBars = listOf(80_000, 60_000))
        battle.enemyHp[0] = null
        battle.enemyHp[1] = null
        val memory = memory(listOf(boss))
        fun turn(breaks: Int, hp: Int?) = memory.turn {
            lastEnemy { copy(breaks = breaks) }.copy(enemyHp = listOf(null, null, hp))
        }.enemies.single()!!.let { it.hp to it.maxHp }

        assertEquals(90_000 to 100_000, turn(breaks = 2, hp = 90_000))
        assertEquals(80_000 to 80_000, turn(breaks = 1, hp = null))
        assertEquals(50_000 to 60_000, turn(breaks = 0, hp = 50_000))
        assertEquals(2, memory.slotOfEnemy(0))
    }

    private fun BattleMemory.enemies(vararg hp: Int?) = turn {
        copy(enemyHp = hp.toList(), enemies = hp.map(::gauge))
    }.run {
        enemies.filterNotNull().filter { it.hp > 0 }.map { Triple(it.className, it.hp, it.maxHp) } to (wave to waves)
    }

    private fun gauge(hp: Int?) = EnemyGauge(hp != null, targeted = false, breaks = 0, charge = 0, maxCharge = null)

    private val listed = listOf(BattleSetup.Enemy(className = "lancer", maxHp = 77))

    @Test
    fun enemiesOfStoryBattles() {
        val memory = memory(listed, story = StoryFinder(StoryFinderTest.bundled))
        // The reserve counts as another wave, as it did in the training
        assertEquals(
            listOf(Triple("saber", 2207, 2207), Triple("saber", 1004, 1004), Triple("saber", 1807, 1807)) to (1 to 2),
            memory.enemies(2207, 1004, 1807),
        )
        assertEquals("마슈의 특훈 (1000008/1)", "${memory.found}")
        assertEquals(emptySet(), memory.newEnemies())

        // The one in the middle was only hurt. Nobody can tell that the left one is new, but it is the same to the model
        assertEquals(
            listOf(Triple("saber", 2207, 2207), Triple("saber", 900, 1004), Triple("saber", 2207, 2207)) to (1 to 2),
            memory.enemies(2207, 900, 2207),
        )
        assertEquals(setOf(2), memory.newEnemies())
        assertEquals(emptySet(), memory.newEnemies())

        // Now there is room for one more, so nobody is left in reserve
        assertEquals(
            listOf(Triple("saber", 3227, 3227), Triple("saber", 10, 1004)) to (1 to 1),
            memory.enemies(3227, 10, null),
        )
    }

    @Test
    fun reserveEntersAnEmptyPlace() {
        val guard = BattleSetup.Enemy(className = "caster", maxHp = 500, maxCharge = 4)
        val boss = BattleSetup.Enemy(className = "ruler", maxHp = 9_000, maxCharge = 5)
        val battle = StoryBattle("1/1", "Boss", emptySet(), listOf(StoryBattle.Wave(mapOf(1 to boss), listOf(guard))))
        val memory = memory(listed, story = StoryFinder(listOf(battle)))
        memory.enemies(null, 9_000, null)

        assertEquals(
            listOf(Triple("ruler", 8_000, 9_000), Triple("caster", 500, 500)),
            memory.enemies(null, 8_000, 500).first,
        )
        assertEquals(1 to 2, memory.slotOfEnemy(0) to memory.slotOfEnemy(1))
    }

    @Test
    fun whatEnemiesCanLeaveOnWhom() {
        fun cast(to: EnemyCast.To, kind: BuffKind) = EnemyCast(to, Buff(kind, 0.2, turns = 3.0))
        val boss = BattleSetup.Enemy(
            className = "ruler",
            maxHp = 9_000,
            casts = listOf(cast(EnemyCast.To.SELF, BuffKind.ATK_UP), cast(EnemyCast.To.FOES, BuffKind.DEF_DOWN)),
        )
        val guard = boss.copy(maxHp = 500, casts = listOf(cast(EnemyCast.To.ALLIES, BuffKind.DEF_UP)))
        val battle = StoryBattle("1/1", "Boss", emptySet(), listOf(StoryBattle.Wave(mapOf(0 to boss, 1 to guard))))
        val memory = memory(listed, story = StoryFinder(listOf(battle)))
        memory.enemies(9_000, 500, null)

        fun kinds(isEnemy: Boolean, position: Int) = memory.castsOn(isEnemy, position).map { it.kind }
        assertEquals(listOf(BuffKind.ATK_UP, BuffKind.DEF_UP), kinds(isEnemy = true, 0))
        assertEquals(listOf(BuffKind.DEF_UP), kinds(isEnemy = true, 1))
        assertEquals(listOf(BuffKind.DEF_DOWN), kinds(isEnemy = false, 0))
    }

    @Test
    fun hugeReservesDoNotGoBeyondTheTraining() {
        val battle = StoryFinderTest.bundled.single { it.key == "1000008/1" }
        val wave = battle.waves[0].run { copy(reserve = List(5) { reserve }.flatten()) }
        val memory = memory(listed, story = StoryFinder(listOf(battle.copy(waves = listOf(wave)))))

        assertEquals(1 to 3, memory.enemies(2207, 1004, 1807).second)
    }

    @Test
    fun onlyTheFirstLookIsLookedUp() {
        val finder = StoryFinder(StoryFinderTest.bundled)
        val memory = memory(listed, story = finder)
        assertEquals(listOf(Triple("lancer", 5, 77)), memory.enemies(null, null, 5).first)
        assertEquals("lancer", memory.enemies(2207, 1004, 1807).first.first().first)
        assertNull(memory.found)
    }

    @Test
    fun hiddenChargeGoesOn() {
        val memory = memory()
        fun turn(charge: Int?) =
            memory.turn { lastEnemy { copy(charge = charge, maxCharge = charge?.let { 3 }) } }.enemies[2]!!.charge

        assertEquals(listOf(1, 2, 3, 0, 1), listOf(1, null, null, null, 1).map { turn(it) })
    }

    @Test
    fun fallenServantsAreReplaced() {
        val memory = memory()
        memory.turn()
        memory.follow(listOf(0, 3, 2))
        assertEquals(
            listOf(4),
            memory.state(hand).reserve.map { it.servant.collectionNo }.map {
                if (it ==
                    11
                ) {
                    4
                } else {
                    0
                }
            },
        )

        // An empty slot means that nobody is left to enter
        memory.follow(listOf(0, 3, null))
        val state = memory.state(hand)
        assertNull(state.front[2])
        assertEquals(emptyList(), state.reserve)
    }

    @Test
    fun masterSkillsComeBack() {
        val memory = memory()
        memory.turn()
        memory.masterSkillUsed(0)
        assertEquals(listOf(10, 0, 0), memory.state(hand).masterCooldowns)
        assertEquals(listOf(9, 0, 0), memory.turn().masterCooldowns)

        memory.turnOffMasterSkills()
        assertEquals(List(3) { BattleMemory.NEVER_READY }, memory.turn().masterCooldowns)
    }

    @Test
    fun npThatCantBeReadIsNoOldNp() {
        val memory = memory()
        battle.allyNp = listOf(80, 80, 80)
        assertEquals(80.0, memory.turn().front[0]!!.np)
        battle.allyNp = listOf(null, 90, 100)
        assertEquals(listOf(0.0, 90.0, 100.0), memory.turn().front.map { it!!.np })
    }

    /** "A1 B1 Q2 B3 A3" */
    @Test
    fun `the model gets the stars and the code of each card`() {
        val setup = BattleSetup(listOf("2", "17", "37"), codes = listOf(listOf(0, 5, 5, 0, 7), List(5) { 0 }))
        val memory = BattleMemory(BattlePlan(setup, tables))
        battle.stars = 6
        battle.cardStars = listOf(3, 0, 1, 2, 0)
        val seen = memory.turn().hand

        assertEquals(listOf(3, 0, 1, 2, 0), seen.map { it.stars })
        // From the account. Of two Buster cards, only one has a code, and nothing is known about the third servant
        assertEquals(listOf(5, null, 0, null, null), seen.map { it.code })
        // The card itself knows it better
        val shown = SeenHand(hand.cards.zip(listOf(9, 7, null, 0, null)) { card, code -> card.copy(code = code) })
        assertEquals(listOf(9, 7, 0, 0, null), memory.state(shown).hand.map { it.code })
    }

    /** Every skill of these two takes at least 5 turns */
    private fun withAppends(append2: Int, append5: Int) = BattleMemory(
        BattlePlan(
            BattleSetup(listOf("2", "17"), append2 = listOf(append2), append5 = listOf(append5)),
            tables,
        ),
    )

    @Test
    fun theSecondAppendSkillGivesNpAtTheStart() {
        battle.allyNp = listOf(null, null, null)
        for ((level, np) in listOf(0 to 0.0, 1 to 10.0, 9 to 18.0, 10 to 20.0)) {
            val memory = withAppends(level, 0)
            assertEquals(listOf(np, 0.0), memory.turn().front.take(2).map { it!!.np }, "level $level")
            // It was used up by now, or nobody knows
            assertEquals(0.0, memory.turn().front[0]!!.np)
        }
    }

    @Test
    fun theFifthAppendSkillShortensTheFirstCooldowns() {
        for ((level, reloads) in listOf(0 to 0, 1 to 1, 5 to 1, 6 to 2, 9 to 2, 10 to 3)) {
            val memory = withAppends(0, level)
            val full = memory.turn().front[0]!!.servant.skills.map { it.cooldown(10) }
            for (skill in 0..2) memory.skillUsed(0, skill, isRefused = false)

            assertEquals(
                full.mapIndexed { skill, turns -> if (skill < reloads) turns - 1 else turns },
                memory.state(hand).front[0]!!.cooldowns,
                "level $level",
            )
            // Each skill only once
            memory.skillUsed(0, 0, isRefused = false)
            assertEquals(full[0], memory.state(hand).front[0]!!.cooldowns[0], "level $level")
        }
    }

    @Test
    fun aSkillThatWasUsedBeforeHadItsShorterCooldown() {
        val memory = withAppends(0, 1)
        battle.onCooldown += 0 to 0
        val full = memory.turn().front[0]!!.servant.skills.map { it.cooldown(10) }
        memory.skillUsed(0, 1, isRefused = false)

        assertEquals(full[1], memory.state(hand).front[0]!!.cooldowns[1])
    }

    @Test
    fun hpIsMeasuredAgainstTheFirstLook() {
        val memory = memory()
        val servant = memory.turn().front[0]!!
        assertEquals(10_000, servant.maxHp)
        // A servant of a lower level is weaker, too
        assertEquals(servant.servant.atk * 10_000.0 / servant.servant.hp, servant.atk.toDouble(), 1.0)

        assertEquals(10_000, memory.turn { copy(allyHp = listOf(2_000, null, 1)) }.front[0]!!.maxHp)
        assertEquals(listOf(2_000, 10_000, 1), memory.state(hand).front.map { it!!.hp })
    }
}
