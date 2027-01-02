package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.CardAffinityEnum
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.hud.BattleHudLayout
import io.github.fate_grand_automata.scripts.hud.BuffSamples
import io.github.fate_grand_automata.scripts.locations.MasterLocations
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.Skill
import io.github.fate_grand_automata.scripts.models.skill1
import io.github.fate_grand_automata.scripts.models.skills
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Match
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkObject
import kotlin.math.abs
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * A battle that opens and closes what is tapped, for everything that taps in a battle: [game] with its real [SkillCaster] and
 * [FrontLine].
 *
 * Each picture is only at its own place, and a tap only counts where something is. The time only goes on while somebody waits, for
 * `TimeSource.Monotonic` too, so half a minute takes no time. That has to be undone with `unmockkAll` after each test.
 *
 * @param party names of the servants. Those with the same name look the same
 */
internal class BattlePhone(
    size: Size = Size(1920, 1080),
    private val party: List<String> = listOf("Mash", "Cu", "Emiya", "Medea", "Medusa", "Heracles"),
    reads: BattleReads = BattleReads(),
) : HarnessApi {
    enum class At { Battle, Confirm, Question, Master, Spells, SpellConfirm, Swap, Details, Cards, Notice, Lost }

    /** What a skill can ask. @param options where they are, from the middle of the screen */
    enum class Question(val hasPortraits: Boolean, vararg val options: IntRange) {
        ThreePortraits(true, -900..-300, -299..299, 300..900),
        TwoPortraits(true, -600..-50, 50..600),
        OnePortrait(true, -299..299),
        TwoButtons(false, -300..200, 270..670),
        ThreeButtons(false, -400..0, 100..480, 500..840),
    }

    /** @param slots whose face it looks like, and how much */
    class Card(
        val type: CardTypeEnum,
        val slots: Map<Int, Double>,
        val affinity: CardAffinityEnum = CardAffinityEnum.Normal,
        val isStunned: Boolean = false,
        val hasRibbon: Boolean = false,
    )

    private class Drawn(val look: Any, val at: Location, val score: Double = 0.95)

    private class Picture(val look: Any, private val brightness: Int = 0) : Pattern by blank {
        override fun pixels() = Pixels(1, 1, byteArrayOf(brightness.toByte()))
        override fun close() = Unit
    }

    /** What the game has done, for example "skill 1 3", "answer 2" or "cancel". Options and cards from 1 */
    val done = mutableListOf<String>()
    var attackTaps = 0
        private set
    var okTaps = 0
        private set

    // What the next skill does
    var asksToConfirm = false
    var questions = emptyList<Question>()

    /** Buttons that can't be chosen now */
    var greyed = emptySet<Int>()
    var canClose = true

    /** Closing a question leads back to the one whether to use the skill, which can be closed as well. */
    var isNested = false

    /** How far below its usual place the close button of a question is */
    var closeShift = 0
    var animation = 2.seconds
    var onUsed: () -> Unit = {}

    /** Where a master skill leads instead of doing what it should */
    var masterLeadsTo: At? = null

    /** Where the list of Command Spells does not open, or asks for nothing */
    var areSpellsForbidden = false
    var isSpellIgnored = false

    /** How long the old servant is still in the picture after an Order Change */
    var isSlowFor = Duration.ZERO

    // By slot and by place in the reserve. `null` where nobody is left
    val front = mutableListOf<Int?>(0, 1, 2)
    val reserve = mutableListOf(3, 4, 5)
    var support: Int? = null

    /** By member */
    val looks = party.toMutableList()

    /** So often, a tap on Attack only closes something else */
    var menus = 0
    var hand = (0..4).map { Card(CardTypeEnum.Buster, mapOf(it % 3 to 0.9)) }

    /** What is above the open cards. `null` = on a server where nobody can read that */
    var screenshot: Pixels? = null

    /** By slot, how much the face on the card of its Noble Phantasm looks like the servant */
    var nps = emptyMap<Int, Double>()

    /** For so long after they were opened, the cards change their places. */
    var cardsFlyFor = 1.seconds
    var isFast = true
    var refusedNp: Int? = null

    /** Cards that miss the first tap */
    val missing = mutableSetOf<Int>()

    var now = Duration.ZERO
        private set
    private var busyUntil = Duration.ZERO
    private var opened = Duration.ZERO
    private var screen = At.Battle
    private var goOn: () -> Unit = {}
    private var details = 0
    private var asked = ArrayDeque<Question>()
    private val swap = mutableSetOf<Int>()
    private val picked = mutableListOf<String>()
    private var before = front.toList()

    /** `null` during an animation */
    val at get() = screen.takeIf { now >= busyUntil }

    /** Skills that are ready look like used ones until then. */
    val isBright get() = attackBrightness() == BRIGHT

    private val fake = FakeScreens()
    val log get() = fake.log
    override val messages = fake.messages
    override val talk = fake.talk
    override val places = places(size)
    override val pictures = mockk<Pictures> {
        every { this@mockk[any()] } answers { Picture(firstArg<Marks>()) }
        every { folder(any(), any()) } answers {
            val pictures = if (firstArg<String>() == "crit_digits") CardMarkTest.DIGITS else CardMarkTest.CODES
            pictures.mapValues { (_, it) -> mockk<Pattern>(relaxUnitFun = true) { every { pixels() } returns it } }
        }
    }
    override val locations = locations(size, withBattle = true)
    private val middle = with(locations) { Location().xFromCenter().x }
    private val end = with(locations) { Location().xFromRight().x }
    override val prefs = fake.prefs.apply {
        every { waitBeforeCards } returns 5.seconds
        every { npCardDetectionSimilarity } returns 0.8
    }
    override val images = mockk<IImageLoader> {
        every { this@mockk[any(), any()] } answers { Picture(firstArg<Images>()) }
    }

    init {
        val clock = Class.forName("kotlin.time.MonotonicTimeSource").getField("INSTANCE").get(null)
        mockkObject(clock, recordPrivateCalls = true)
        every { clock["read"]() } answers { now.inWholeNanoseconds }

        val master = MasterLocations(locations, images, this, messages)
        every { locations.battle.master.masterSkillOpenClick } answers { master.masterSkillOpenClick }
        every { locations.battle.master.locate(any<Skill.Master>()) } answers {
            master.locate(firstArg<Skill.Master>())
        }
        every { locations.battle.master.commandSpellSearchRegion } returns master.commandSpellSearchRegion
        every { locations.battle.master.cancelCommandSpellRegion } returns master.cancelCommandSpellRegion
        every { locations.battle.master.locate(any<Skill.CommandSpell>()) } answers {
            master.locate(firstArg<Skill.CommandSpell>())
        }
    }

    private val line = FrontLine(this)
    val game = run {
        val layout = BattleHudLayout(
            isWide = locations.isWide,
            firstSkills = FieldSlot.list.map { locations.battle.locate(it.skill1()) },
            attack = locations.battle.attackClick,
            stageCountX = 0,
        )

        val hud = mockk<BattleHudReader> {
            every { this@mockk.layout } returns layout
            every { isSupported } answers { screenshot != null }
            every { buffWindow } returns BuffSamples.window
            every { this@mockk.screenshot() } answers { checkNotNull(screenshot) }
        }

        LiveBattleGame(this, hud, line, SkillCaster(this, line, hud), swipe = mockk(), reads)
    }

    /** Whoever is in front has been seen after that. */
    fun start() = apply {
        game.start(party)
        game.members()
    }

    // What can be seen

    private fun attackBrightness() =
        BRIGHT - (100 * (1 - ((now - busyUntil) / 600.milliseconds)).coerceIn(0.0, 1.0)).toInt()

    private fun drawn(): List<Drawn> = when (at) {
        null, At.Lost, At.Swap -> emptyList()

        At.Battle, At.Master -> battle()

        At.Confirm -> battle() + Drawn(Images.SkillUse, fromMiddle(0, 362)) +
            listOfNotNull(Drawn(Marks.DialogClose, confirmClose).takeIf { isNested })

        At.Spells -> battle() + Drawn(Marks.DialogClose, spellsClose)

        At.SpellConfirm -> battle() + Drawn(Marks.DialogClose, spellsClose) +
            Drawn(Images.Cancel, fromMiddle(-141, 860))

        // The Attack button can be seen behind it
        At.Question -> battle() + Drawn(Marks.DialogClose, closeButton())

        At.Details -> listOf(Drawn(face(details), locations.battle.servantDetailsFaceCardRegion.center))

        At.Cards -> cards()

        At.Notice -> emptyList()
    }

    private fun battle() = with(locations.battle) {
        val shown = if (now < busyUntil + isSlowFor) before else front

        FieldSlot.list.filter { shown[it.index] != null }.flatMap { slot ->
            val member = shown[slot.index]!!

            listOfNotNull(
                Drawn(Images.ServantExist, servantPresentRegion(slot).center),
                Drawn("Portrait of ${looks[member]}", servantChangeCheckRegion(slot).center),
                Drawn(Images.ServantCheckSupport, servantChangeSupportCheckRegion(slot).center)
                    .takeIf { member == support },
            )
        } + Drawn(Images.BattleScreen, screenCheckRegion.center) + Drawn(Images.BattleMenu, Location(end - 298, 400)) +
            Drawn(Images.CommandSpell, spellLabel)
    }

    private fun cards(): List<Drawn> {
        val flies = opened + cardsFlyFor - now
        val shift = if (flies > Duration.ZERO) 1 + (flies / 100.milliseconds).toInt() % 4 else 0

        return hand.flatMapIndexed { i, card ->
            val x = CARDS[(i + shift) % 5]
            val type = when (card.type) {
                CardTypeEnum.Buster -> Images.Buster
                CardTypeEnum.Arts -> Images.Arts
                CardTypeEnum.Quick -> Images.Quick
                CardTypeEnum.Unknown -> null
            }
            val affinity = when (card.affinity) {
                CardAffinityEnum.Weak -> Images.Weak
                CardAffinityEnum.Resist -> Images.Resist
                CardAffinityEnum.Normal -> null
            }

            listOfNotNull(
                type?.let { Drawn(it, fromMiddle(x, 1180)) },
                affinity?.let { Drawn(it, fromMiddle(x + 160, 640)) },
                Drawn(Images.Stun, fromMiddle(x - 130, 1020)).takeIf { card.isStunned },
                Drawn(Images.Support, fromMiddle(x + 110, 870)).takeIf { card.hasRibbon },
            ) + card.slots.map { (slot, score) -> Drawn(face(slot), fromMiddle(x, 850), score) }
        } + nps.map { (slot, score) -> Drawn(face(slot), fromMiddle(NPS[slot], 300), score) } +
            Drawn(if (isFast) Marks.BattleSpeedDouble else Marks.BattleSpeedNormal, speedButton)
    }

    private fun face(slot: Int) = "Face of ${front[slot]?.let { looks[it] }}"
    private fun fromMiddle(x: Int, y: Int) = Location(middle + x, y)
    private fun closeButton() =
        if (asked.first().hasPortraits) fromMiddle(916, 302 + closeShift) else fromMiddle(938, 360 + closeShift)
    private val confirmClose = fromMiddle(938, 360)
    private val spellsClose = fromMiddle(928, 300)

    /** Below the icon, on both shapes of screens */
    private val spellLabel = locations.battle.master.commandSpellSearchRegion.center
    private val speedButton = places.speedRegion.center

    // What a tap does

    private fun tap(place: Location) {
        fun hits(other: Location) = abs(place.x - other.x) <= 40 && abs(place.y - other.y) <= 40
        val x = place.x - middle

        when (at) {
            null, At.Lost -> Unit

            At.Battle -> tapBattle(::hits)

            At.Confirm -> if (hits(fromMiddle(400, 850))) {
                okTaps++
                goOn()
            } else if (isNested && hits(confirmClose)) {
                done += "cancel use"
                screen = At.Battle
            }

            At.Question -> {
                val question = asked.first()
                // Portraits are as high as the servants of an Order Change
                val heights = if (question.hasPortraits) 550..1050 else 780..980
                val option = question.options.indexOfFirst { x in it && place.y in heights }
                if (hits(closeButton())) {
                    if (!canClose) return
                    done += "cancel"
                    screen = if (isNested) At.Confirm else At.Battle
                } else if (option >= 0 && (question.hasPortraits || option !in greyed)) {
                    done += "answer ${option + 1}"
                    asked.removeFirst()
                    ask()
                }
            }

            At.Spells -> {
                val spell = listOf(586..854, 890..1154).indexOfFirst { x in -790..780 && place.y in it }
                if (hits(spellsClose)) {
                    done += "close spells"
                    screen = At.Battle
                } else if (spell >= 0 && !isSpellIgnored) {
                    goOn = { ask("spell ${spell + 1}") }
                    screen = At.SpellConfirm
                }
            }

            At.SpellConfirm -> if (hits(fromMiddle(400, 850))) {
                okTaps++
                goOn()
            }

            At.Master -> Skill.Master.list.forEachIndexed { i, skill ->
                if (hits(locations.battle.master.locate(skill))) {
                    use {
                        when {
                            masterLeadsTo != null && masterLeadsTo != At.Question -> screen = masterLeadsTo!!
                            i == 2 && masterLeadsTo == null -> screen = At.Swap
                            else -> ask("master ${i + 1}")
                        }
                    }
                }
            }

            At.Swap -> if (hits(fromMiddle(0, 1260))) {
                changeOrder()
            } else if (place.y in 550..850) {
                (x + 1200).floorDiv(400).takeIf { it in 0..5 }?.let { swap += it }
            }

            At.Details -> if (hits(Location(end - 300, 940))) screen = At.Battle

            At.Cards -> tapCards(x, place.y, isSpeed = hits(speedButton))

            At.Notice -> if (hits(Location(end - 300, 540))) screen = At.Cards
        }
    }

    private fun tapBattle(hits: (Location) -> Boolean) = with(locations.battle) {
        when {
            hits(attackClick) -> {
                attackTaps++
                if (menus > 0) {
                    menus--
                } else {
                    screen = At.Cards
                    opened = now
                }
            }

            hits(Location(end - 298, 640)) -> screen = At.Master

            hits(Location(spellLabel.x, 150)) -> if (!areSpellsForbidden) screen = At.Spells

            else -> for (slot in FieldSlot.list) {
                slot.skills().forEachIndexed { i, skill ->
                    if (hits(locate(skill))) use { ask("skill ${slot.position} ${i + 1}") }
                }
                if (hits(servantOpenDetailsClick(slot))) {
                    details = slot.index
                    screen = At.Details
                }
            }
        }
    }

    private fun use(next: () -> Unit) {
        goOn = next
        if (asksToConfirm) screen = At.Confirm else next()
    }

    private var skill = ""

    private fun ask(name: String) {
        skill = name
        asked = ArrayDeque(questions)
        ask()
    }

    private fun ask() {
        if (asked.isEmpty()) {
            done += skill
            onUsed()
            animate()
        } else {
            screen = At.Question
        }
    }

    private fun animate() {
        screen = At.Battle
        busyUntil = now + animation
    }

    private fun changeOrder() {
        val slot = swap.singleOrNull { it < 3 } ?: return
        val back = swap.singleOrNull { it >= 3 }?.minus(3) ?: return
        swap.clear()
        before = front.toList()
        front[slot] = reserve[back].also { reserve[back] = front[slot]!! }
        done += "swap ${slot + 1} ${back + 1}"
        animate()
    }

    private fun tapCards(x: Int, y: Int, isSpeed: Boolean) {
        val np = NPS.indexOfFirst { x in it - 250..it + 250 }
        val card = CARDS.indexOfFirst { x in it - 200..it + 200 }
        when {
            isSpeed -> isFast = !isFast
            y in 60..560 && np in nps -> if (np == refusedNp) screen = At.Notice else pick("np${np + 1}")
            y in 750..1300 && card >= 0 -> if (!missing.remove(card)) pick("${card + 1}")
        }
    }

    /** The third one starts the attack. Before that, a second tap takes a card back. */
    private fun pick(card: String) {
        if (!picked.remove(card)) picked += card
        if (picked.size < 3) return
        done += "attack ${picked.joinToString(" ")}"
        picked.clear()
        animate()
    }

    // The API

    private fun pass(time: Duration) {
        now += time
    }

    private fun waitUntil(timeout: Duration, isThere: () -> Boolean): Boolean {
        val end = now + timeout
        while (!isThere()) {
            if (now >= end) return false
            pass(100.milliseconds)
        }

        return true
    }

    override fun Region.findAll(pattern: Pattern, similarity: Double?) = drawn()
        .filter { it.look == (pattern as Picture).look && it.score >= (similarity ?: 0.8) }
        .map { Match(Region(it.at.x - 1, it.at.y - 1, 2, 2), it.score) }
        .filter { it.region in this }

    override fun Region.exists(image: Pattern, timeout: Duration, similarity: Double?) =
        waitUntil(timeout) { findAll(image, similarity).isNotEmpty() }

    override fun Region.waitVanish(image: Pattern, timeout: Duration, similarity: Double?) =
        waitUntil(timeout) { findAll(image, similarity).isEmpty() }

    override fun Region.getPattern(tag: String): Pattern {
        val servant = drawn().firstOrNull { it.look is String && Region(it.at, Size(1, 1)) in this }

        return Picture(servant?.look ?: "Something else", attackBrightness())
    }

    override fun Location.click(times: Int) = tap(this).also { pass(100.milliseconds) }

    override fun Duration.wait(applyMultiplier: Boolean) = pass(this)

    override fun <T> useSameSnapIn(block: () -> T) = block()

    override fun <T> useColor(block: () -> T) = block()

    override fun Region.isWhite() = no()

    override fun Region.isBlack() = no()

    override fun Region.detectText(outlinedText: Boolean, upscale: Boolean) = no()

    override fun Map<Pattern, Region>.exists(timeout: Duration, similarity: Double?, requireAll: Boolean) = no()

    private fun no(): Nothing = error("This game can't do that")

    companion object {
        /** The shapes of the emulator and of a phone */
        val SIZES = listOf(Size(1920, 1080), Size(2340, 1080))

        private const val BRIGHT = 200

        // Their middle, from the middle of the screen
        private val CARDS = listOf(-1024, -512, 0, 512, 1024)
        private val NPS = listOf(-470, 0, 474)

        private val blank = mockk<Pattern>(relaxed = true)
    }
}
