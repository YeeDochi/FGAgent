package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AllyState
import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.EnemyCast
import io.github.fate_grand_automata.scripts.ai.EnemyState
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.mean
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/** Everything that was read from one screenshot of the battle screen. */
class BattleView(
    val hud: BattleHud,
    /** By slot and skill */
    val skills: List<List<SkillIcon>>,
    /** Of each card over the Attack button, `null` where they can't be read */
    val cardStars: List<Int?> = emptyList(),
    val facts: BattleFacts = BattleFacts(),
)

/**
 * One battle: what the screen shows, plus what has to be remembered because it isn't shown.
 *
 * Whatever can't be read keeps its last value or gets a guess, because the model has no "unknown". The buffs of
 * skills are not in here:
 * [io.github.fate_grand_automata.scripts.ai.SimpleBuffTracker] adds them, and [BuffWatch] those on the screen.
 *
 * All positions are 0-based. A "member" is a position in [BattlePlan.members].
 *
 * @param story knows the enemies of many battles. They are used instead of those of the [plan] if this is one of them
 */
class BattleMemory(private val plan: BattlePlan, private val story: StoryFinder? = null) {
    private val allies = plan.members.map { Ally(it) }

    /** The member in each screen slot */
    private val front = MutableList(SLOTS) { slot -> slot.takeIf { it in allies.indices } }
    private val reserve = (SLOTS until allies.size).toMutableList()

    private var masterCooldowns = List(SKILLS) { 0 }
    private var areMasterSkillsRefused = false
    private val areMasterSkillsOff get() = areMasterSkillsRefused || plan.mysticCode == null

    /** 1-based once the first turn has started */
    var turn = 0
        private set

    /** 1-based once the first turn has started */
    var wave = 0
        private set
    private var waves = plan.setup.waves.size
    private var stars: Int? = null
    private var cardStars = emptyList<Int?>()
    private var foes = Foes(emptyList())
    private var enemiesLeft: Int? = null
    private var commandSpells: Int? = null
    private val deck = CardDeck()
    private var spellsAtMost = Int.MAX_VALUE

    /** What the last look saw, if it was less than there can be without one that was used */
    private var fewerSpells: Int? = null

    /** Whether the wave is still that of the battle before the party was revived, see [goesOnFrom] */
    private var isRevived = false

    /** What is known about this wave from outside of the screen */
    var found: StoryFinder.Found? = null
        private set

    fun memberAt(slot: Int) = front[slot]?.let { plan.members[it] }

    val standing get() = front.map { it != null }

    /**
     * The party was revived, and this is the same battle. Call it before the first turn.
     *
     * The enemies are as they were, and so is what the Master has used. The servants are new here: they have full HP and NP, and
     * their skills are read from the screen.
     */
    fun goesOnFrom(before: BattleMemory) {
        turn = before.turn
        wave = before.wave
        waves = before.waves
        foes = before.foes
        found = before.found
        masterCooldowns = before.masterCooldowns
        // The party may only have been recognised now, and its Mystic Code with it
        areMasterSkillsRefused = before.areMasterSkillsRefused
        spellsAtMost = before.spellsAtMost
        isRevived = true
    }

    /**
     * Call this at the start of each turn, before [follow] and [see].
     *
     * @param counter "1/3" next to "BATTLE"
     * @param isSameWave whether the counter still looks the same. Only counts if it can't be read.
     */
    fun beginTurn(counter: BattleHud.Wave?, isSameWave: Boolean) {
        if (turn > 0) {
            for (member in front.filterNotNull()) allies[member].hasPlayed = true
        }
        turn++
        foes.turn++

        val now = counter?.current ?: if (wave > 0 && (isSameWave || isRevived)) wave else wave + 1
        isRevived = false
        waves = counter?.total ?: max(waves, now)
        if (now != wave) {
            wave = now
            found = null
            val listed = plan.setup.waves
            foes = Foes(listed.getOrNull(now.coerceAtMost(listed.size) - 1).orEmpty(), isGuess = now > listed.size)
        }

        if (turn > 1) {
            if (!areMasterSkillsOff) masterCooldowns = masterCooldowns.map { max(it - 1, 0) }
            for (member in front.filterNotNull()) allies[member].onTurnPassed()
        }
    }

    /**
     * Who stands where now.
     *
     * @param members by slot, `null` if nobody is there
     */
    fun follow(members: List<Int?>) {
        for ((slot, member) in members.withIndex()) {
            if (member == front[slot]) continue

            front[slot] = member?.takeIf { it in allies.indices }
            // An empty slot means that nobody is left in the reserve
            if (member == null) reserve.clear() else reserve -= member
        }
    }

    /** @param atk by member, as their details in this battle have it */
    fun knowAtk(atk: Map<Int, Int>) = atk.forEach { (member, value) -> allies.getOrNull(member)?.atk = value }

    fun see(view: BattleView) {
        for ((slot, member) in front.withIndex()) {
            if (member == null) continue
            allies[member].see(view.hud.allyHp[slot], view.hud.allyNp[slot], view.skills[slot])
            view.facts.allyLevels[slot]?.let { allies[member].level = it }
        }
        // A run can start in the middle of a battle, but it never counts too many
        view.facts.turn?.takeIf { it > turn }?.let { turn = it }
        commandSpells = view.facts.commandSpells?.let(::spells)
        stars = view.hud.stars
        cardStars = view.cardStars
        // After the first turn, enemies are hurt and look like those of no battle
        if (foes.turn == 0 && found?.isLikely != false) recognize(view.hud, view.facts.enemiesLeft)
        foes.see(view.hud, view.facts)
        enemiesLeft = view.facts.enemiesLeft?.takeIf { it >= foes.standing }
    }

    /**
     * They only become fewer in a battle, so one that was used does not come back because its strokes were still lit. And without one that
     * was used here they don't become fewer, unless two looks say so: all are dark as long as an animation dims the screen.
     */
    private fun spells(read: Int): Int {
        val isSudden = spellsAtMost != Int.MAX_VALUE && read < spellsAtMost && read != fewerSpells
        fewerSpells = read.takeIf { isSudden }
        if (!isSudden) spellsAtMost = min(read, spellsAtMost)

        return spellsAtMost
    }

    /** The first look can be wrong, so one that is certain takes the place of a guess. */
    private fun recognize(hud: BattleHud, enemiesLeft: Int?) {
        val found = story?.look(wave, max(waves, wave), hud, enemiesLeft) ?: return
        if (this.found != null && found.isLikely) return
        this.found = found
        foes = Foes(
            found.wave.front.values.toList(),
            found.wave.front.keys.toList(),
            found.wave.reserve,
            isGuess = found.isLikely,
        )
    }

    /** Positions in [AiBattleState.enemies] where somebody else stands since the last call */
    fun newEnemies(): Set<Int> = foes.entered.toSet().also { foes.entered.clear() }

    /** @param isRefused the game didn't let us, so it is not offered again in this battle */
    fun skillUsed(slot: Int, skill: Int, isRefused: Boolean) {
        val member = front[slot] ?: return
        allies[member].skillUsed(skill, isRefused)
        if (!isRefused && allies[member].shufflesCards(skill)) deck.shuffled()
    }

    fun masterSkillUsed(skill: Int) {
        val cooldown =
            plan.mysticCode?.skills?.getOrNull(skill)?.cooldown(MASTER_SKILL_LEVEL) ?: UNKNOWN_MASTER_COOLDOWN
        masterCooldowns = masterCooldowns.mapIndexed { i, it -> if (i == skill) cooldown else it }
        if (plan.mysticCode?.skills?.getOrNull(skill)?.isCardShuffle == true) deck.shuffled()
    }

    fun commandSpellUsed() {
        spellsAtMost = max((commandSpells ?: 0) - 1, 0)
    }

    /** For the rest of the battle. Some quests forbid them. */
    fun turnOffCommandSpells() {
        spellsAtMost = 0
    }

    /** For the rest of the battle. Some quests come with their own Mystic Code. */
    fun turnOffMasterSkills() {
        areMasterSkillsRefused = true
        masterCooldowns = List(SKILLS) { NEVER_READY }
    }

    /** @param back position in [AiBattleState.reserve] */
    fun orderChanged(slot: Int, back: Int) {
        val leaving = front[slot] ?: return
        front[slot] = reserve[back]
        reserve[back] = leaving
    }

    fun targetPicked(enemy: Int) {
        foes.target = enemy
    }

    /** Where the enemy with this position in [AiBattleState.enemies] is on the screen */
    fun slotOfEnemy(enemy: Int) = foes.list[enemy].slot

    /**
     * What the enemies of this wave can have left on somebody. Empty if nobody knows these enemies.
     *
     * @param position in [AiBattleState.enemies] or in [AiBattleState.front]
     */
    fun castsOn(isEnemy: Boolean, position: Int): List<Buff> = foes.list.flatMapIndexed { i, foe ->
        foe.spec.casts.filter {
            when (it.to) {
                EnemyCast.To.SELF -> isEnemy && i == position
                EnemyCast.To.ALLIES -> isEnemy
                EnemyCast.To.FOES -> !isEnemy
            }
        }.map { it.buff }
    }

    fun state(hand: SeenHand): AiBattleState {
        val later = laterWaves()

        return AiBattleState(
            front = front.mapIndexed { slot, member ->
                member?.let { allies[it].state() }?.let {
                    if (slot in
                        hand.stunned
                    ) {
                        it.copy(buffs = it.buffs + STUNNED)
                    } else {
                        it
                    }
                }
            },
            reserve = reserve.map { allies[it].state() },
            enemies = foes.states(),
            target = foes.target,
            hand = hand.forModel(stars, cardStars).map { card ->
                val owner = card.slot?.let(::memberAt)
                if (card.code == null && owner != null) card.copy(code = owner.codeOn(card.card)) else card
            },
            turn = turn,
            wave = wave,
            waves = wave + later.size,
            mysticCode = plan.mysticCode,
            masterCooldowns = masterCooldowns,
            field = found?.field?.ifEmpty { null } ?: plan.setup.field,
            orderChangeAllowed = plan.setup.orderChange,
            remainingWavesHp = later.map { enemies -> enemies.sumOf { it.totalHp } },
            nextWaveEnemyCount = later.firstOrNull()?.size ?: 0,
            enemiesLeft = enemiesLeft ?: 0,
            commandSpells = commandSpells ?: 0,
            waveTurn = if (wave == 1) turn else foes.turn + 1,
            cardsLeft = deck.left(turn, front.filterNotNull()),
            later = knownWaves().map { enemies -> enemies.map { it?.let(::unseen) } },
        )
    }

    /** As they will be when their wave begins */
    private fun unseen(enemy: BattleSetup.Enemy) = Foe(enemy, slot = 0, enemy, guessedHp = null).state(turn = 0)

    /** One for each wave that is still to come, as the game counts them. Empty where nobody knows who is in it. */
    private fun knownWaves(): List<List<BattleSetup.Enemy?>> {
        val left = max(waves, wave) - wave
        val found = found
        val known = when {
            found == null -> plan.setup.waves.drop(wave)

            // Others like them will come, but nobody knows who
            found.isLikely -> emptyList()

            else -> found.later.map { wave -> List(SLOTS) { wave.front[it] } + wave.reserve }
        }

        return List(left) { known.getOrElse(it) { emptyList() } }
    }

    /**
     * In the training, a wave never had more than 3 enemies: those of the reserve came as a wave of their own. So they
     * count as one here too, or the model would believe that the battle is almost over.
     */
    private fun laterWaves(): List<List<BattleSetup.Enemy>> {
        val left = max(waves, wave) - wave
        val found = found
        val known = if (found != null) {
            (listOf(foes.waiting) + found.later.map { it.front.values + it.reserve })
                .flatMap { it.chunked(SLOTS) }
                .take(max(left, TRAINED_WAVES - wave))
        } else {
            plan.setup.waves.drop(wave).take(left)
        }

        return known + List(max(left - known.size, 0)) { listOf(UNKNOWN_LATER_ENEMY) }
    }

    private inner class Ally(private val member: BattlePlan.Member) {
        private var hp: Int? = null
        private var maxHp: Int? = null
        private var np: Int? = null
        private val cooldowns = MutableList(SKILLS) { 0 }

        /** What each icon looks like when the skill is ready */
        private val icons = arrayOfNulls<GrayImage>(SKILLS)
        private val refused = mutableSetOf<Int>()

        /** This turn. If a tap gets lost, the icon still looks ready, and the model would pick the skill forever. */
        private val used = mutableSetOf<Int>()

        /** Skills whose cooldown was already a turn shorter, thanks to an append skill */
        private val reloaded = mutableSetOf<Int>()

        /** As the screen has shown it */
        var level: Int? = null
        var atk: Int? = null

        /** Was in front when a turn ended */
        var hasPlayed = false

        fun onTurnPassed() {
            cooldowns.replaceAll { max(it - 1, 0) }
            used.clear()
        }

        fun see(hp: Int?, np: Int?, skills: List<SkillIcon>) {
            if (hp != null) {
                this.hp = hp
                // Everybody starts with full HP. If we came later, the tables are a better guess.
                val isMore = member.hp != null && hp > member.hp
                if (wave == 1 || maxHp != null || hasPlayed || isMore) maxHp = max(maxHp ?: 0, hp)
            }
            // An old value is worse than none
            this.np = np
            skills.forEachIndexed(::see)
        }

        private fun see(skill: Int, icon: SkillIcon) {
            // Servants enter with every skill they have ready, so the first look at a ready one is the one to compare to
            if (icons[skill] == null && icon.look == SkillIcon.Look.Ready) icons[skill] = icon.picture
            val ready = icons[skill]
            if (ready == null) {
                // Used before we came into this battle, or not unlocked
                cooldowns[skill] = if (icon.look == null) NEVER_READY else 1
                if (icon.look != null) reloaded += skill
                return
            }

            val isReady = skill !in refused && skill !in used &&
                icon.picture.width == ready.width && icon.picture.height == ready.height &&
                MatchTemplate(ready).scoreAt(icon.picture, 0, 0) >= SAME_ICON &&
                icon.picture.mean() >= SAME_BRIGHTNESS * max(ready.mean(), 1.0)
            cooldowns[skill] = if (isReady) 0 else max(cooldowns[skill], 1)
        }

        fun shufflesCards(skill: Int) = member.servant.skills.getOrNull(skill)?.isCardShuffle == true

        fun skillUsed(skill: Int, isRefused: Boolean) {
            val cooldown = member.cooldown(skill)
            val isShorter = !isRefused && cooldown > 1 && reloaded.size < member.reloads && reloaded.add(skill)
            cooldowns[skill] = if (isShorter) cooldown - 1 else cooldown
            used += skill
            if (isRefused) refused += skill
        }

        fun state(): AllyState {
            val servant = member.servant
            val craftEssence = member.craftEssence
            // What the party screen has shown. In a battle it can be more, thanks to passive skills
            val knownHp = listOfNotNull(member.hp, maxHp).maxOrNull()
            val fullHp = knownHp ?: (servant.hp + (craftEssence?.hp ?: 0))
            // HP and ATK grow alike with the level, and only HP is on the battle screen
            val growth = (fullHp - (craftEssence?.hp ?: 0)) / servant.hp.toDouble()

            return AllyState(
                servant = servant,
                hp = hp ?: fullHp,
                np = np?.toDouble() ?: if (hasPlayed) 0.0 else member.startingNp,
                cooldowns = cooldowns.toList(),
                buffs = member.startingBuffs,
                craftEssence = craftEssence,
                npLevel = member.npLevel,
                skillLevels = member.skillLevels,
                maxHp = fullHp,
                atk = atk ?: member.atk ?: ((servant.atk * growth).roundToInt() + (craftEssence?.atk ?: 0)),
                level = level ?: member.level ?: 0,
                isMaxHpGuess = knownHp == null,
            )
        }
    }

    private class Foe(
        /** `null` if the setup doesn't list this enemy */
        val listed: BattleSetup.Enemy?,
        var slot: Int,
        /** Only for those that aren't listed */
        guess: BattleSetup.Enemy,
        private var guessedHp: Int?,
        /** Turns after the start of the wave, for those of the reserve */
        enteredAt: Int = 0,
        /** Whether [listed] is only what the wave before had */
        private var isGuess: Boolean = false,
    ) {
        var hp: Int? = null
        var isAlive = true
        var wasSeen = false
        private var breaks: Int? = null
        private var charge = 0
        private var chargeReadAt = enteredAt
        private var maxCharge: Int? = null

        // As the screen has shown them
        private var level: Int? = null
        private var className: String? = null

        val spec = listed ?: guess

        fun see(level: Int?, className: String?) {
            this.level = level ?: this.level
            this.className = className ?: this.className
        }

        fun see(gauge: EnemyGauge, turn: Int) {
            if (gauge.breaks != null && gauge.breaks != breaks) {
                breaks = gauge.breaks
                hp = null // Belongs to the previous bar
            }
            // Fewer arrows than listed means that part of the gauge is hidden
            val charge = gauge.charge
            val most = gauge.maxCharge
            if (charge != null && most != null && (listed == null || most >= listed.maxCharge)) {
                this.charge = charge
                chargeReadAt = turn
                maxCharge = most
            }
        }

        fun seeHp(hp: Int) {
            // Nobody stands up with other HP, so this is somebody else in the same place
            if (wasSeen && !isAlive && hp > 0 && hp != this.hp) {
                level = null
                className = null
                isGuess = true
            }
            // The first look at the HP is the best guess of the maximum
            if (listed == null && !wasSeen && hp > 0) guessedHp = hp
            this.hp = hp
            wasSeen = true
            isAlive = hp > 0
        }

        /** HP of the current bar and of those after it. The setup lists every bar of the enemy. */
        private fun bars(): Pair<Int, List<Int>> {
            val first = guessedHp ?: spec.maxHp
            val all = listOf(first) + spec.breakBars
            val left = breaks ?: spec.breakBars.size
            // If the screen shows more than are listed, the others are a guess
            val shown = all.takeLast(left + 1) + List(max(left + 1 - all.size, 0)) { first }

            return shown.first() to shown.drop(1)
        }

        /** Bosses with a class of their own have the icon of another one, so what is listed counts more. */
        private fun classShown(): String {
            val listed = listed?.className.orEmpty()

            return if (isGuess) className ?: listed else listed.ifBlank { className.orEmpty() }
        }

        fun state(turn: Int): EnemyState {
            val (bar, breakBars) = bars()
            val hp = this.hp ?: bar
            val most = maxCharge ?: spec.maxCharge

            return EnemyState(
                className = classShown().ifBlank { UNKNOWN_CLASS },
                hp = if (isAlive) hp else 0,
                maxHp = max(bar, hp),
                // Gauges fill by one per enemy turn and empty after the NP
                charge = if (most > 0) (charge + turn - chargeReadAt) % (most + 1) else 0,
                maxCharge = most,
                buffs = spec.buffs.map { it.copy(isInnate = true) },
                // Somebody else can have the same HP
                attribute = spec.attribute.takeIf { !isGuess || className == spec.className },
                atk = spec.atk,
                breakBars = breakBars,
                npAoe = spec.isNpAoe,
                npMult = spec.npMult,
                maxActions = spec.maxActions,
                critRate = spec.critRate,
                skillCount = spec.skillCount,
                level = level ?: 0,
            )
        }
    }

    /**
     * The enemies of one wave: those that the setup lists, then those that only the screen shows.
     *
     * @param slots where the listed ones stand, `null` if that has to be found out
     * @param reserve will enter once others have fallen
     */
    private class Foes(
        listed: List<BattleSetup.Enemy>,
        slots: List<Int>? = null,
        reserve: List<BattleSetup.Enemy> = emptyList(),
        isGuess: Boolean = false,
    ) {
        val list = listed.mapIndexed { i, enemy ->
            Foe(enemy, slots?.get(i) ?: i, enemy, null, isGuess = isGuess)
        }.toMutableList()
        private val reserve = reserve.toMutableList()

        /** Positions in [list] where somebody from the reserve has taken the place of another one */
        val entered = mutableSetOf<Int>()
        var target = 0

        /** Turns since the wave has started */
        var turn = 0
        private var areSlotsKnown = slots != null
        private var isFull = false

        /** Those who are still to come. An empty place after the first turn means that nobody is left to take it. */
        val waiting get() = if (turn == 0 || isFull) reserve.toList() else emptyList()

        val standing get() = list.count { it.isAlive }

        fun see(hud: BattleHud, facts: BattleFacts) {
            val present = (0 until SLOTS).filter { hud.enemies[it].present || hud.enemyHp[it] != null }
            isFull = present.size == SLOTS
            matchSlots(present, hud.enemyHp)
            letReserveIn(hud.enemyHp)

            for (foe in list) foe.see(hud.enemies[foe.slot], turn)
            list.withIndex().filter { (_, foe) -> hud.enemies[foe.slot].targeted }.singleOrNull()?.let {
                target =
                    it.index
            }

            // If not a single number was read, all of it failed, and the last known values are better
            if (list.any { hud.enemyHp[it.slot] != null }) {
                for (foe in list) {
                    val hp = hud.enemyHp[foe.slot]
                    when {
                        hp != null -> foe.seeHp(hp)

                        // Only the number is hidden
                        hud.enemies[foe.slot].present -> {}

                        // The slot is empty while others can be read
                        else -> foe.isAlive = false
                    }
                }
            }
            for (foe in list) foe.see(facts.enemyLevels[foe.slot], facts.enemyClasses[foe.slot])
            if (list.getOrNull(target)?.isAlive != true) target = max(list.indexOfFirst { it.isAlive }, 0)
        }

        /** Finds out which enemy is drawn in which slot, so that every living one on the screen has an entry. */
        private fun matchSlots(present: List<Int>, hp: List<Int?>) {
            if (present.isNotEmpty() && !areSlotsKnown) {
                // A lone enemy is not always drawn in the first slot, so the setup is matched from left to right
                areSlotsKnown = true
                val slots = if (present.size >= list.size) {
                    present.take(list.size)
                } else if (list.map { it.slot }.containsAll(present)) {
                    null
                } else {
                    (present + (SLOTS - 1 downTo 0).filter { it !in present }.take(list.size - present.size)).sorted()
                }
                slots?.forEachIndexed { i, slot -> list[i].slot = slot }
            }

            for (slot in present) {
                if (list.any { it.slot == slot } || hp[slot] == 0) continue

                list += fromReserve(hp[slot])?.let { Foe(it, slot, it, null, enteredAt = turn) }
                    ?: Foe(null, slot, guess(), hp[slot])
            }
        }

        /** All that can be said about an enemy that isn't listed: it may be like the first one of the wave, but of any class. */
        private fun guess(): BattleSetup.Enemy {
            val first = list.firstOrNull()?.spec ?: return BattleSetup.Enemy(maxHp = UNKNOWN_HP)

            return BattleSetup.Enemy(maxHp = first.maxHp).run {
                if (first.maxCharge > 0) copy(maxCharge = first.maxCharge) else this
            }
        }

        /** Who enters with these HP */
        private fun fromReserve(hp: Int?) = reserve.firstOrNull { it.maxHp == hp }?.also { reserve -= it }

        /**
         * Enemies of the reserve take the places of those who fell in the last turn. Only their HP give that away.
         */
        private fun letReserveIn(hp: List<Int?>) {
            for ((i, foe) in list.withIndex()) {
                val now = hp[foe.slot]
                if (now == null || now == foe.hp || !foe.wasSeen) continue
                val enemy = fromReserve(now) ?: continue

                list[i] = Foe(enemy, foe.slot, enemy, null, enteredAt = turn)
                entered += i
            }
        }

        fun states() = list.map { it.state(turn) }
    }

    companion object {
        /** The cooldown of skills that must not be used, and of those that aren't unlocked. The training used it too. */
        const val NEVER_READY = 99

        /** For how long doesn't show on the cards */
        private val STUNNED = Buff(BuffKind.STUN, turns = 1.0)

        private const val SLOTS = 3
        private const val SKILLS = 3
        private const val MASTER_SKILL_LEVEL = 10
        private const val UNKNOWN_MASTER_COOLDOWN = 13
        private const val UNKNOWN_HP = 100_000

        /** The most that the model has met in the training */
        private const val TRAINED_WAVES = 3

        /** Stands for a wave that nobody knows, as it does in `advisor.py` in FGAgent */
        private val UNKNOWN_LATER_ENEMY = BattleSetup.Enemy(maxHp = 10_000)

        /** Isn't in the tables, so it counts as neutral */
        private const val UNKNOWN_CLASS = "unknown"

        private const val SAME_ICON = 0.80
        private const val SAME_BRIGHTNESS = 0.78
    }
}
