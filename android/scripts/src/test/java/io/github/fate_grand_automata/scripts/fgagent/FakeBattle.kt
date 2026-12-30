package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.BuffIcon
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.SeenBuff
import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlin.random.Random

/** A battle that only consists of what [TurnPlayer] can see and do. Everything it is asked to do goes to [done]. */
class FakeBattle(size: Int = 6) : BattleGame {
    val done = mutableListOf<String>()

    /** Members by slot */
    val front = MutableList<Int?>(3) { it }
    val reserve = (3 until size).toMutableList()

    var hand = hand("A1 B1 Q2 B3 A3")

    /** What the small cards look like. `null` if they can't be read */
    var small: SeenHand? = hand
    var allyNp = listOf<Int?>(0, 0, 0)
    var readyNps = emptySet<CommandCard.NP>()
    val enemyHp = mutableListOf<Int?>(30_000, 40_000, 50_000)
    var target = 2
    var stars: Int? = 12

    /** Of each small card. Empty if they can't be read */
    var cardStars = emptyList<Int?>()
    var wave: BattleHud.Wave? = BattleHud.Wave(1, 3)
    var facts = BattleFacts()

    /** Member to skill */
    val onCooldown = mutableSetOf<Pair<Int, Int>>()
    val refused = mutableSetOf<Pair<Int, Int>>()

    /** Taps on skills do nothing, but the game doesn't complain either */
    var losesTaps = false
    var areMasterSkillsRefused = false

    private var areCardsOpen = false

    override fun look(): BattleView {
        check(!areCardsOpen) { "The cards are open" }

        val enemies = enemyHp.mapIndexed { i, hp ->
            EnemyGauge(hp != null, targeted = i == target && hp != null, breaks = 0, charge = 0, maxCharge = 3)
        }
        val skills = front.map { member ->
            List(3) { skill ->
                val look = when {
                    member == null -> null
                    (member to skill) in onCooldown -> SkillIcon.Look.Cooldown
                    else -> SkillIcon.Look.Ready
                }
                SkillIcon(look, icon(member ?: 9, skill, isDark = look == SkillIcon.Look.Cooldown))
            }
        }

        return BattleView(
            BattleHud(List(3) { 10_000 }, allyNp, enemyHp.toList(), enemies, stars, wave),
            skills,
            cardStars,
            facts,
        )
    }

    /** Otherwise it is a server whose icons can't be read */
    var showsBuffs = false

    /** By owner, as [look] shows them */
    val icons = mutableMapOf<BuffOwner, List<BuffIcon>>()

    /** What the windows say. `null` if they can't be read */
    val windows = mutableMapOf<BuffOwner, List<SeenBuff>?>()
    override val visibleBuffs = BuffKind.entries.toSet() - BuffKind.OTHER - BuffKind.NP_DMG_BOOST
    override fun buffIcons() = icons.toMap().takeIf { showsBuffs }

    override fun readBuffs(owner: BuffOwner, icons: List<BuffIcon>): List<SeenBuff>? {
        check(!areCardsOpen)
        done += "read $owner"

        return windows.getValue(owner)
    }

    override fun members() = front.toList()

    /** What the details of the servants say */
    var attacks = emptyMap<Int, Int>()
    override fun atk() = attacks

    override fun isSameWave() = true

    override fun smallHand() = small

    override fun openCards(): SeenHand {
        check(!areCardsOpen)
        areCardsOpen = true
        done += "open"

        return hand
    }

    override fun readyNps() = readyNps.also { check(areCardsOpen) }

    override fun closeCards() {
        check(areCardsOpen)
        areCardsOpen = false
        done += "close"
    }

    override fun attack(cards: List<CommandCard>) {
        check(areCardsOpen)
        areCardsOpen = false
        done +=
            "attack " +
            cards.joinToString(" ") {
                if (it is CommandCard.NP) "NP${CommandCard.NP.list.indexOf(it) + 1}" else "$it"
            }
    }

    override fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean {
        val member = checkNotNull(front[slot])
        done +=
            "skill ${slot + 1}.${skill + 1}" + (target?.let { " on ${it + 1}" } ?: "") +
            (choice?.let { " option ${it.option}" } ?: "")
        if ((member to skill) in refused) return false
        if (!losesTaps) onCooldown += member to skill

        return true
    }

    override fun useMasterSkill(skill: Int, target: Int?): Boolean {
        done += "master ${skill + 1}" + (target?.let { " on ${it + 1}" } ?: "")

        return !areMasterSkillsRefused
    }

    var areSpellsRefused = false

    override fun useCommandSpell(spell: AiAction.Spell, target: Int): Boolean {
        done += "spell $spell on ${target + 1}"

        return !areSpellsRefused
    }

    override fun changeOrder(slot: Int, back: Int): Boolean {
        done += "order ${slot + 1} ${back + 1}"
        if (areMasterSkillsRefused) return false
        front[slot] = reserve[back].also { reserve[back] = front[slot]!! }

        return true
    }

    override fun pickTarget(slot: Int) {
        done += "target ${slot + 1}"
        target = slot
    }

    companion object {
        /** "A1" = Arts card of the first slot, "Q?" = Quick card of somebody, "??" = stunned, "A1!" = stunned but clear */
        fun hand(text: String) = SeenHand(
            text.split(' ').map { card ->
                SeenHand.Card(
                    CardTypeEnum.entries.firstOrNull { it.name.startsWith(card[0]) } ?: CardTypeEnum.Unknown,
                    slot = card[1].digitToIntOrNull()?.minus(1),
                    isStunned = card[0] == '?' || card.endsWith('!'),
                )
            },
        )

        private fun icon(member: Int, skill: Int, isDark: Boolean): GrayImage {
            val random = Random(member * 3 + skill)

            return GrayImage(15, 15, FloatArray(15 * 15) { random.nextInt(80, 250) * (if (isDark) 0.4f else 1f) })
        }
    }
}
