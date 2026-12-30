package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.enums.CardAffinityEnum
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.hud.BuffIcon
import io.github.fate_grand_automata.scripts.hud.BuffWindowReader
import io.github.fate_grand_automata.scripts.hud.SeenBuff
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.fate_grand_automata.scripts.models.EnemyTarget
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.Skill
import io.github.fate_grand_automata.scripts.models.skills
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.Swiper
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * The battle on the screen.
 *
 * Reads and taps the same as `BattleState` and `Executor` in `harness/` in FGAgent.
 */
@ScriptScope
class LiveBattleGame @Inject constructor(
    api: HarnessApi,
    private val hud: BattleHudReader,
    private val frontLine: FrontLine,
    private val caster: SkillCaster,
    private val swipe: Swiper,
    private val reads: BattleReads,
) : HarnessApi by api,
    BattleGame,
    AutoCloseable {
    private val icons by lazy {
        SkillIconReader(listOf(Marks.SkillFrame, Marks.SkillFrameLit).map { pictures[it].pixels() })
    }
    private val smallCards by lazy { SmallCardReader(pictures[Marks.SupportSmall].pixels()) }

    private val marks by lazy {
        CardMarkReader(
            digits = pictures.folder("crit_digits").pixels(),
            codes = pictures.folder("command_codes", isColor = true).pixels(),
        )
    }

    private var lastScreen: Pixels? = null
    private var waveCounter: Pattern? = null

    /** It is a setting that the game keeps, so it is only looked at until the button was seen once. */
    private var isSpeedSet = false

    /** By member */
    private val atk = mutableMapOf<Int, Int>()

    /** @param party names of the servants */
    fun start(party: List<String>) {
        close()
        atk.clear()
        frontLine.start(party)
    }

    /** There is always an enemy. If none is in view, something still covers the screen, and allies would seem to have fallen too. */
    override fun look(): BattleView {
        repeat(CLEAR_LOOKS) { i ->
            val view = lookOnce()
            if (view.hud.enemies.any { it.present }) {
                if (i > 0) talk.say("No enemy was in view at first, so it looked ${i + 1} times")
                return view
            }
            WINDOW_POLL.wait()
        }

        return lookOnce()
    }

    private fun lookOnce(): BattleView {
        val screen = hud.screenshot()
        lastScreen = screen

        return BattleView(
            hud.read(screen),
            FieldSlot.list.map { slot -> List(3) { icons.read(screen, hud.layout.skillIcon(slot.index, it)) } },
            if (reads(BattleValue.CardStars)) marks.smallStars(screen, hud.layout.attackButton) else emptyList(),
            hud.facts(screen, reads),
        )
    }

    override val visibleBuffs get() = hud.buffs.visible

    override fun buffIcons(): Map<BuffOwner, List<BuffIcon>>? {
        val screen = lastScreen?.takeIf { hud.isSupported } ?: return null

        return FieldSlot.list.indices.associate {
            BuffOwner(isEnemy = false, it) to hud.buffs.ofAlly(screen, hud.layout, it)
        } + EnemyTarget.list.indices.associate {
            BuffOwner(isEnemy = true, it) to hud.buffs.ofEnemy(screen, hud.layout, it)
        }
    }

    override fun readBuffs(owner: BuffOwner, icons: List<BuffIcon>): List<SeenBuff>? {
        val place = if (owner.isEnemy) BuffWindowReader.Place.Enemy else BuffWindowReader.Place.Ally
        if (owner.isEnemy) {
            swipe.hold(locations.battle.locate(EnemyTarget.list[owner.slot]))
        } else {
            locations.battle.servantOpenDetailsClick(FieldSlot.list[owner.slot]).click()
            places.servantDetailsBuffsClick.click()
        }

        val buffs = listedBuffs(place, icons)

        // Beside the window, where a tap closes it. Its X is over the Command Spells, if no window has opened.
        locations.battle.extraInfoWindowCloseClick.click()
        val isClosed = (1..WINDOW_LOOKS).any {
            val isOpen = hud.buffWindow.isOpen(hud.screenshot(), place)
            if (isOpen) WINDOW_POLL.wait()
            !isOpen
        }
        if (!isClosed || !caster.waitForBattle()) throw ScreenLostException("The window with the buffs did not close")

        return buffs
    }

    /** From the open window. The list is moved if it is longer. */
    private fun listedBuffs(place: BuffWindowReader.Place, icons: List<BuffIcon>): List<SeenBuff>? {
        val first = listPage(place) ?: return null
        val pages = BuffWindowReader.Pages(first)
        var page = first
        var stood = 0
        // The game ignores a swipe now and then
        while (page.isFull && !pages.hasAll(icons) && stood < 2) {
            val from = places.buffListSwipeFrom
            swipe(from, from - Location(0, BuffWindowReader.PITCH * 2 * 9 / 10))
            page = listPage(place) ?: return null
            val hasMoved = pages.add(page) ?: return null
            stood = if (hasMoved) 0 else stood + 1
        }

        return pages.buffs
    }

    /** Once it stands still */
    private fun listPage(place: BuffWindowReader.Place): BuffWindowReader.Page? {
        var before: BuffWindowReader.Page? = null
        repeat(WINDOW_LOOKS) {
            val screen = hud.screenshot()
            val now = if (hud.buffWindow.isOpen(screen, place)) hud.buffWindow.read(screen, place) else null
            if (now != null && now == before) return now
            before = now
            WINDOW_POLL.wait()
        }

        return null
    }

    override fun members(): List<Int?> {
        updateFront()

        return frontLine.members.toList()
    }

    private fun updateFront() = frontLine.update { member ->
        if (reads(BattleValue.AllyAtk)) {
            val seen = hud.buffWindow.atk(hud.screenshot())
            if (seen != null) atk[member] = seen
            talk.say("The ATK of member ${member + 1} is ${seen ?: "not clear"}")
        }
    }

    override fun atk() = atk.toMap()

    override fun isSameWave(): Boolean = useSameSnapIn {
        val region = locations.battle.master.stageCountRegion
        val isSame = waveCounter?.let { region.exists(it, similarity = prefs.stageCounterSimilarity) } ?: false
        if (!isSame) {
            waveCounter?.close()
            waveCounter = region.getPattern("Wave counter")
        }

        isSame
    }

    override fun smallHand(): SeenHand? {
        var unclear: SeenHand? = null
        repeat(SMALL_HAND_LOOKS) { i ->
            // The cards may still be moving, or something covers them
            if (i > 0) 300.milliseconds.wait()
            val screen = lastScreen.takeIf { i == 0 } ?: hud.screenshot()

            val seen = readSmallHand(screen)
            if (seen?.isComplete == true) return seen.withSmallCodes(screen)
            unclear = seen ?: unclear
        }
        val what = unclear?.let { "only partly clear: $it" } ?: "not clear"
        talk.say("The small cards are $what. So the card screen is opened for a look")

        return null
    }

    private fun readSmallHand(screen: Pixels): SeenHand? {
        val attack = hud.layout.attackButton
        val colors = smallCards.colors(screen, attack) ?: return null
        val faces = frontLine.faces().mapValues { (_, face) -> listOf(face.pixels()) }
        val owners = smallCards.owners(screen, attack, faces, supportSlot())

        return SeenHand(colors.zip(owners) { color, owner -> SeenHand.Card(color, owner) })
    }

    /** The pictures for it are only of the Korean server. */
    private fun reads(value: BattleValue) = hud.isSupported && value in reads

    private fun SeenHand.withSmallCodes(screen: Pixels): SeenHand {
        if (!reads(BattleValue.CardCodes)) return this
        val codes = marks.smallCodes(screen, hud.layout.attackButton)

        return SeenHand(cards.zip(codes) { card, code -> card.copy(code = code) })
    }

    private fun supportSlot() = frontLine.support?.let { frontLine.members.indexOf(it) }?.takeIf { it >= 0 }

    override fun openCards(): SeenHand {
        // The first tap may only have closed a menu, for example after a master skill that failed
        val isOpen = (1..2).any {
            locations.battle.attackClick.click()
            locations.battle.screenCheckRegion.waitVanish(images[Images.BattleScreen], 5.seconds)
        }
        if (!isOpen) throw ScreenLostException("The Attack button did not open the card screen")

        val hand = waitForCards().withBigMarks()
        useSameSnapIn { speedUp() }

        return hand
    }

    /** The cards once they lie still, but no later than the player has set. */
    private fun waitForCards(): SeenHand {
        val start = TimeSource.Monotonic.markNow()
        var before: Pair<SeenHand, Set<CommandCard.NP>>? = null
        minOf(CARDS_FLY_IN, prefs.waitBeforeCards).wait()
        while (start.elapsedNow() < prefs.waitBeforeCards) {
            val now = useSameSnapIn { readCards() to readyNps() }
            if (now == before && now.first.isComplete) return now.first
            before = now
            CARDS_POLL.wait()
        }

        return useSameSnapIn { readCards() }
    }

    private fun SeenHand.withBigMarks(): SeenHand {
        val (hasStars, hasCodes) = reads(BattleValue.CardStars) to reads(BattleValue.CardCodes)
        if (!hasStars && !hasCodes) return this
        val screen = hud.screenshot()
        val center = locations.scriptArea.center.x
        val stars = if (hasStars) marks.bigStars(screen, center) else emptyList()
        val codes = if (hasCodes) marks.bigCodes(screen, center) else emptyList()

        return SeenHand(
            cards.mapIndexed { i, card ->
                // The ribbon of the support is where the code is, so "none" may only mean that it covers one
                val code = codes.getOrNull(i)?.takeIf { it != 0 || card.slot != supportSlot() }
                card.copy(stars = stars.getOrNull(i), code = code)
            },
        )
    }

    /** At the normal speed everything in a battle takes longer, and nobody is there to press the button. */
    private fun speedUp() {
        if (isSpeedSet || prefs.isRehearsal) return
        val region = places.speedRegion
        if (pictures[Marks.BattleSpeedDouble] !in region) {
            val button = region.find(pictures[Marks.BattleSpeedNormal]) ?: return
            button.region.click()
            talk.say("The battle speed was normal, now it is double")
        }
        isSpeedSet = true
    }

    private fun readCards(): SeenHand {
        val support = supportSlot()
        val ofSupport = CommandCard.Face.list
            .filter { support != null && images[Images.Support] in locations.attack.supportCheckRegion(it) }

        // Buffs can hide the ribbon. If no card has one, the support has to be found by the face, too.
        val faces = frontLine.faces().filterKeys { ofSupport.isEmpty() || it != support }

        return SeenHand(
            CommandCard.Face.list.map { card ->
                val type = type(card)

                SeenHand.Card(
                    type = type,
                    slot = if (card in ofSupport) {
                        support
                    } else {
                        frontLine.whoIsIn(locations.attack.servantMatchRegion(card), faces, CARD_FACE_SIMILARITY)
                    },
                    affinity = if (type == CardTypeEnum.Unknown) CardAffinityEnum.Normal else affinity(card),
                    isStunned = isStunned(card),
                )
            },
        )
    }

    private fun areCardsOpen() = useSameSnapIn { CommandCard.Face.list.any { type(it) != CardTypeEnum.Unknown } }

    private fun type(card: CommandCard.Face): CardTypeEnum {
        val region = locations.attack.typeRegion(card)

        return when {
            images[Images.Buster] in region -> CardTypeEnum.Buster
            images[Images.Arts] in region -> CardTypeEnum.Arts
            images[Images.Quick] in region -> CardTypeEnum.Quick
            else -> CardTypeEnum.Unknown
        }
    }

    private fun isStunned(card: CommandCard.Face) = listOf(
        Images.Stun,
        Images.Immobilized,
        Images.StunBuster,
        Images.StunArts,
        Images.StunQuick,
    ).map { images[it] } in locations.attack.typeRegion(card).copy(y = 930, width = 248, height = 188)

    private fun affinity(card: CommandCard.Face): CardAffinityEnum {
        val region = locations.attack.affinityRegion(card)

        return when {
            images[Images.Weak] in region -> CardAffinityEnum.Weak
            images[Images.Resist] in region -> CardAffinityEnum.Resist
            else -> CardAffinityEnum.Normal
        }
    }

    override fun readyNps(): Set<CommandCard.NP> = useSameSnapIn {
        val faces = frontLine.faces()

        CommandCard.NP.list.filterIndexed { slot, np ->
            faces[slot]?.let {
                locations.attack.servantNPMatchRegion(np).exists(it, similarity = prefs.npCardDetectionSimilarity)
            } ?: false
        }.toSet()
    }

    override fun closeCards() {
        // The game can miss a tap while it is busy. The Attack button is in the same place on wide screens, so the second one is
        // only for cards that are still there
        val isClosed = (1..2).any { time ->
            if (time == 1 || areCardsOpen()) locations.attack.backClick.click()
            caster.waitForBattle()
        }
        if (!isClosed) throw ScreenLostException("The card screen did not close")
        300.milliseconds.wait()
    }

    override fun attack(cards: List<CommandCard>) {
        for (card in cards) {
            locations.attack.clickLocation(card).click()
            if (card is CommandCard.NP) {
                250.milliseconds.wait()
                // Closes the notice that this NP can't be used
                (locations.battle.extraInfoWindowCloseClick - Location(0, 400)).click()
            }
            BETWEEN_CARDS.wait()
        }

        // One more card for each NP, in case the game didn't take it. These taps do nothing after three cards.
        val spare = CommandCard.Face.list - cards.toSet()
        for (card in spare.take(cards.count { it is CommandCard.NP })) {
            locations.attack.clickLocation(card).click()
            BETWEEN_CARDS.wait()
        }

        // A card that was tapped while it still moved may not be taken. Another tap on one that was takes it back, but by the
        // fifth card three of them are played in any case.
        for (card in CommandCard.Face.list) {
            if (hasAttackStarted()) return
            talk.say("The card screen is still open, so one more card is played")
            locations.attack.clickLocation(card).click()
        }
    }

    /** Only the card screen has the button for the speed. */
    private fun hasAttackStarted() =
        places.speedRegion.waitVanish(pictures[Marks.BattleSpeedDouble], ATTACK_STARTS_WITHIN)

    override fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean {
        val field = FieldSlot.list[slot]
        val isUsed = caster.useSkill(field.skills()[skill], target, choice)

        if (isUsed && choice?.kind == SkillChoice.Kind.transform) {
            frontLine.transformed(field)
            updateFront()
        }

        return isUsed
    }

    override fun useMasterSkill(skill: Int, target: Int?) = caster.useMasterSkill(Skill.Master.list[skill], target)

    override fun useCommandSpell(spell: AiAction.Spell, target: Int) = caster.useCommandSpell(spell, target)

    override fun changeOrder(slot: Int, back: Int): Boolean {
        val field = FieldSlot.list[slot]
        val isSwapped = caster.changeOrder(field, back)
        if (isSwapped) frontLine.orderChanged(field, back)

        return isSwapped
    }

    override fun pickTarget(slot: Int) {
        locations.battle.locate(EnemyTarget.list[slot]).click()
        500.milliseconds.wait()
        // Exit any extra menu
        locations.battle.extraInfoWindowCloseClick.click()

        if (!caster.waitForBattle()) {
            throw ScreenLostException(
                "The battle screen did not come back after picking a target",
            )
        }
    }

    override fun close() {
        frontLine.close()
        waveCounter?.close()
        waveCounter = null
        lastScreen = null
    }

    private companion object {
        const val SMALL_HAND_LOOKS = 3
        const val WINDOW_LOOKS = 10
        const val CLEAR_LOOKS = 10
        val WINDOW_POLL = 200.milliseconds
        const val CARD_FACE_SIMILARITY = 0.5
        val BETWEEN_CARDS = 350.milliseconds
        val CARDS_FLY_IN = 600.milliseconds
        val CARDS_POLL = 100.milliseconds
        val ATTACK_STARTS_WITHIN = 2.seconds
    }
}
