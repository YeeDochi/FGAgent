package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import io.github.fate_grand_automata.scripts.models.CommandCard as Card

/** Nothing can be done in [battle], so whatever is legal in a test comes from what the test has added. */
class LegalActionsTest {
    private val plain = skill()
    private val forAlly = skill(needsAlly = true)
    private val orderChange = skill(isOrderChange = true)

    private val battle = AiBattleState(
        front = List(3) { ally() },
        reserve = emptyList(),
        enemies = listOf(enemy(), null, null),
        target = 0,
        hand = emptyList(),
        turn = 1,
        wave = 1,
        waves = 3,
        mysticCode = null,
        masterCooldowns = listOf(0, 0, 0),
    )

    private fun skill(
        needsAlly: Boolean = false,
        isOrderChange: Boolean = false,
        minNp: List<Double> = listOf(0.0),
        minStars: List<Int> = listOf(0),
    ) = SkillInfo(
        cooldown = listOf(8),
        needsAlly = needsAlly,
        isOrderChange = isOrderChange,
        minNp = minNp,
        minStars = minStars,
        features = listOf(emptyMap()),
    )

    private fun ally(
        vararg skills: SkillInfo,
        hp: Int = 10_000,
        np: Double = 0.0,
        cooldowns: List<Int> = listOf(0, 0, 0),
        level: Int = 10,
        buffs: List<Buff> = emptyList(),
    ) = AllyState(
        ServantInfo(
            id = 1,
            collectionNo = 1,
            name = "Somebody",
            className = "saber",
            rarity = 5,
            hp = 10_000,
            atk = 10_000,
            deck = emptyList(),
            skills = skills.toList(),
            nps = emptyList(),
            passives = emptyList(),
        ),
        hp = hp,
        np = np,
        cooldowns = cooldowns,
        buffs = buffs,
        skillLevels = List(3) { level },
    )

    private fun enemy(hp: Int = 50_000) = EnemyState("saber", hp, maxHp = 50_000, charge = 0, maxCharge = 3)

    private fun cards(count: Int = 5, stars: Int = 0) = List(count) { HandCard(slot = 0, CardTypeEnum.Arts, stars) }

    private fun front(vararg allies: AllyState?) = battle.copy(front = allies.toList())

    private fun assertLegal(state: AiBattleState, vararg expected: AiAction) =
        assertEquals(expected.toList(), state.legalActions())

    @Test
    fun `nothing is legal if nothing can be done`() = assertLegal(battle)

    @Test
    fun `a skill has to be ready`() = assertLegal(
        front(ally(), ally(plain, plain, plain, cooldowns = listOf(1, 0, 99)), ally()),
        AiAction.ServantSkill(servantIdx = 1, skillIdx = 1, allyTargetIdx = 0),
    )

    @Test
    fun `whoever has fallen does nothing`() =
        assertLegal(front(ally(plain, hp = 0, np = 100.0), null, ally(plain)), AiAction.ServantSkill(2, 0, 0))

    @Test
    fun `some skills need NP and less at a higher level`() {
        val skill = skill(minNp = listOf(50.0, 20.0))

        assertLegal(front(ally(skill, np = 49.9, level = 1)))
        assertLegal(front(ally(skill, np = 50.0, level = 1)), AiAction.ServantSkill(0, 0, 0))
        assertLegal(front(ally(skill, np = 20.0, level = 2)), AiAction.ServantSkill(0, 0, 0))
        // What somebody else has does not count
        assertLegal(front(ally(skill), ally(np = 99.0)))
    }

    @Test
    fun `some skills need stars and less at a higher level`() {
        val skill = skill(minStars = listOf(20, 10))
        fun isLegal(starsPerCard: Int, level: Int) = AiAction.ServantSkill(0, 0, 0) in
            front(ally(skill, level = level)).copy(hand = cards(stars = starsPerCard)).legalActions()

        assertFalse(isLegal(starsPerCard = 3, level = 1))
        assertTrue(isLegal(starsPerCard = 4, level = 1))
        assertFalse(isLegal(starsPerCard = 1, level = 2))
        assertTrue(isLegal(starsPerCard = 2, level = 2))
    }

    @Test
    fun `a skill seal leaves the Noble Phantasm`() = assertLegal(
        front(ally(plain, np = 100.0, buffs = listOf(Buff(BuffKind.SKILL_SEAL))), ally(plain)),
        AiAction.ServantSkill(1, 0, 0),
        AiAction.NoblePhantasm(0),
    )

    @Test
    fun `whoever is stunned or charmed only has cards`() {
        for (kind in listOf(BuffKind.STUN, BuffKind.CHARM)) {
            assertLegal(
                front(ally(plain, np = 100.0, buffs = listOf(Buff(kind))), ally(forAlly)).copy(hand = cards(1)),
                AiAction.ServantSkill(1, 0, 0),
                // Still an ally that others can pick
                AiAction.ServantSkill(1, 0, 1),
                AiAction.CommandCard(0),
            )
        }
    }

    @Test
    fun `a skill for an ally can go to everybody who stands`() {
        assertLegal(
            front(ally(), ally(forAlly), ally()),
            AiAction.ServantSkill(1, 0, 0),
            AiAction.ServantSkill(1, 0, 1),
            AiAction.ServantSkill(1, 0, 2),
        )
        assertLegal(
            front(ally(hp = 0), ally(forAlly), ally()),
            AiAction.ServantSkill(1, 0, 1),
            AiAction.ServantSkill(1, 0, 2),
        )
    }

    @Test
    fun `any other skill is there once with the first ally`() =
        assertLegal(front(null, ally(plain), ally(hp = 0)), AiAction.ServantSkill(1, 0, 0))

    @Test
    fun `skills of the Mystic Code`() {
        val state = front(ally(buffs = listOf(Buff(BuffKind.STUN))), null, ally(hp = 0))
            .copy(mysticCode = MysticCodeInfo("Code", listOf(plain, forAlly, plain)))

        assertLegal(
            state,
            AiAction.MasterSkill(skillIdx = 0, allyTargetIdx = 0),
            AiAction.MasterSkill(1, 0),
            AiAction.MasterSkill(2, 0),
        )
        assertLegal(state.copy(masterCooldowns = listOf(1, 15, 0)), AiAction.MasterSkill(2, 0))
    }

    private val swapping = front(ally(), ally(hp = 0), ally()).copy(
        reserve = List(2) { ally() },
        mysticCode = MysticCodeInfo("Code", listOf(plain, plain, orderChange)),
        masterCooldowns = listOf(1, 1, 0),
    )

    @Test
    fun `an Order Change takes anybody who stands and the first three of the reserve`() {
        assertLegal(
            swapping,
            AiAction.OrderChange(frontIdx = 0, backIdx = 0),
            AiAction.OrderChange(0, 1),
            AiAction.OrderChange(2, 0),
            AiAction.OrderChange(2, 1),
        )
        assertEquals(
            listOf(0, 1, 2, 0, 1, 2),
            swapping.copy(reserve = List(4) { ally() }).legalActions().map { (it as AiAction.OrderChange).backIdx },
        )
    }

    @Test
    fun `an Order Change is not always possible`() {
        assertLegal(swapping.copy(masterCooldowns = listOf(1, 1, 1)))
        assertLegal(swapping.copy(orderChangeAllowed = false))
        assertLegal(swapping.copy(reserve = emptyList()))
        assertLegal(swapping.copy(mysticCode = MysticCodeInfo("Code", listOf(plain, plain))))
        assertLegal(swapping.copy(mysticCode = null))
    }

    @Test
    fun `Command Spells for allies who miss something`() {
        val hurt = front(ally(np = 100.0), ally(hp = 9_999, np = 50.0), ally(hp = 0)).copy(commandSpells = 1)

        assertLegal(
            hurt.copy(front = listOf(ally(np = 99.0), ally(hp = 9_999, np = 100.0), ally(hp = 0))),
            AiAction.CommandSpell(AiAction.Spell.NobleGauge, 0),
            AiAction.CommandSpell(AiAction.Spell.FullHp, 1),
            AiAction.NoblePhantasm(1),
        )
        // Somebody of a low level can have full HP and still less than the tables say
        val unsure = hurt.copy(front = hurt.front.map { it?.copy(isMaxHpGuess = true) })
        assertTrue(unsure.legalActions().none { it == AiAction.CommandSpell(AiAction.Spell.FullHp, 1) })
        assertTrue(hurt.copy(commandSpells = 0).legalActions().none { it is AiAction.CommandSpell })
        assertTrue(hurt.copy(selected = listOf(Card.Face.A)).legalActions().none { it is AiAction.CommandSpell })
    }

    @Test
    fun `the model of today does not know Command Spells`() {
        val state = front(ally(np = 50.0)).copy(commandSpells = 3, hand = cards())

        assertTrue(state.legalActions().any { it is AiAction.CommandSpell })
        assertEquals(
            (0..4).toList(),
            ActionMask56.build(state).indices.filter { ActionMask56.build(state)[it] }.map {
                it -
                    ActionMask56.CARDS
            },
        )
    }

    @Test
    fun `another enemy can be the target once in a turn`() {
        val state = battle.copy(enemies = List(3) { enemy() }, target = 1)

        assertLegal(state, AiAction.SetTarget(0), AiAction.SetTarget(2))
        assertLegal(state.copy(enemies = listOf(enemy(hp = 0), enemy(), enemy())), AiAction.SetTarget(2))
        assertLegal(state.copy(enemies = listOf(enemy(), enemy())), AiAction.SetTarget(0))
        assertLegal(state.copy(targetSwitched = true))
    }

    @Test
    fun `only cards that are there`() =
        assertLegal(battle.copy(hand = cards(2)), AiAction.CommandCard(0), AiAction.CommandCard(1))

    @Test
    fun `after the first card there are only cards and Noble Phantasms`() {
        val before = swapping.copy(
            front = listOf(ally(plain, np = 100.0), ally(np = 100.0), ally()),
            enemies = List(3) { enemy() },
            hand = cards(),
            masterCooldowns = listOf(0, 0, 0),
        )
        val others = before.legalActions().filterNot { it is AiAction.CommandCard || it is AiAction.NoblePhantasm }
        assertEquals(
            setOf(
                AiAction.ServantSkill::class,
                AiAction.MasterSkill::class,
                AiAction.OrderChange::class,
                AiAction.SetTarget::class,
            ),
            others.map { it::class }.toSet(),
        )

        assertLegal(
            before.copy(selected = listOf(Card.Face.B, Card.NP.A)),
            AiAction.CommandCard(0),
            AiAction.CommandCard(2),
            AiAction.CommandCard(3),
            AiAction.CommandCard(4),
            AiAction.NoblePhantasm(1),
        )
    }

    @Test
    fun `a Noble Phantasm needs a full gauge`() = assertLegal(
        front(ally(np = 99.9), ally(np = 100.0), ally(np = 300.0)),
        AiAction.NoblePhantasm(1),
        AiAction.NoblePhantasm(2),
    )

    @Test
    fun `an NP seal leaves the skills`() = assertLegal(
        front(ally(plain, np = 100.0, buffs = listOf(Buff(BuffKind.NP_SEAL)))),
        AiAction.ServantSkill(0, 0, 0),
    )

    @Test
    fun `a Noble Phantasm that takes the life of an ally needs one`() {
        val user = ally(np = 100.0, buffs = listOf(Buff(BuffKind.NP_NEEDS_ALLY)))
        val safe = ally(buffs = listOf(Buff(BuffKind.OTHER, marks = listOf(Buff.NOT_SACRIFICED))))

        assertLegal(front(user, ally(hp = 0), ally()), AiAction.NoblePhantasm(0))
        assertLegal(front(user, safe, ally()), AiAction.NoblePhantasm(0))
        assertLegal(front(user, safe, ally(hp = 0)))
        assertLegal(front(user, null, null))
        // Those in the reserve are safe too
        assertLegal(front(user, null, null).copy(reserve = listOf(ally())))
    }

    @Test
    fun `nothing is legal once the battle is over`() {
        val state = swapping.copy(
            front = List(3) { ally(plain, np = 100.0) },
            enemies = List(3) { enemy() },
            hand = cards(),
            masterCooldowns = listOf(0, 0, 0),
        )

        assertTrue(state.legalActions().isNotEmpty())
        assertLegal(state.copy(isOver = true))
    }

    @Test
    fun `only some skills ask for an ally`() {
        val state = front(ally(plain, forAlly), null, ally())
            .copy(mysticCode = MysticCodeInfo("Code", listOf(forAlly, plain, orderChange)))
        val asking = listOf(
            AiAction.ServantSkill(0, 1, 2),
            AiAction.MasterSkill(0, 2),
            AiAction.CommandSpell(AiAction.Spell.FullHp, 1),
        )
        val others = listOf(
            AiAction.ServantSkill(0, 0, 0),
            AiAction.ServantSkill(1, 0, 0),
            AiAction.ServantSkill(2, 0, 0),
            AiAction.MasterSkill(1, 0),
            AiAction.OrderChange(0, 0),
            AiAction.SetTarget(1),
            AiAction.CommandCard(0),
            AiAction.NoblePhantasm(0),
        )

        assertEquals(asking, (asking + others).filter(state::asksForAlly))
        assertFalse(state.copy(mysticCode = null).asksForAlly(AiAction.MasterSkill(0, 2)))
    }
}
