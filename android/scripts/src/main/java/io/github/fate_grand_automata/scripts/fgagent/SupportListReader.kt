package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantInfo
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HsvCrop
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findTops
import io.github.fate_grand_automata.scripts.hud.gray
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.sample
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import kotlin.math.max

/** Somebody in the support list. */
data class Support(
    /** Where to tap */
    val place: Location,
    val level: Int,
    /** The class is good against these enemies. The game marks that with an orange arrow. */
    val isGood: Boolean = false,
    /** The class is bad against these enemies. A Berserker is both. */
    val isBad: Boolean = false,
    /** `null` if it isn't certain who it is, or if nothing is known about this servant */
    val servant: ServantInfo? = null,
    /** From the game and not from another player */
    val isGuest: Boolean = false,
) {
    /**
     * Roughly their ATK, times how well the class suits the battle.
     *
     * The weights come from simulated battles, see `harness/support_pick.py` in FGAgent.
     */
    val strength: Double
        get() {
            val stars = servant?.rarity ?: UNKNOWN_RARITY
            val suits = if (isGood == isBad) {
                1.0
            } else if (isGood) {
                GOOD
            } else {
                BAD
            }
            val known = if (servant == null) UNKNOWN else 1.0

            return level * (1 + PER_STAR * (stars - 3)) * suits * known
        }

    override fun toString() = listOfNotNull(
        "${servant?.name ?: "an unknown servant"} Lv.$level",
        if (isGood == isBad) {
            null
        } else if (isGood) {
            "good class"
        } else {
            "bad class"
        },
        "guest".takeIf { isGuest },
    ).joinToString()

    companion object {
        /**
         * Nobody has to look further: four stars Lv. 80 of a good class, or five stars Lv. 90 of any.
         */
        const val ENOUGH = 115.0

        private const val GOOD = 1.3
        private const val BAD = 0.7
        private const val PER_STAR = 0.15

        /** The model can't plan with somebody who isn't known, so anybody else about as strong is better. */
        private const val UNKNOWN = 0.5
        private const val UNKNOWN_RARITY = 4
    }
}

/**
 * Where things are in the support list, in script coordinates.
 *
 * @param left the left end of the rows
 * @param headerLeft how far the header is moved to the right on wide screens
 */
class SupportListLayout(private val left: Int, private val headerLeft: Int) {
    /** "Confirm Support Setup", one for each support of another player */
    internal val setupButtons = HudArea(left + 2006.0, 0.0, 370.0, 1440.0)
    internal val guestMarks = HudArea(left + 2140.0, LIST_TOP, 120.0, LIST_BOTTOM - LIST_TOP)
    internal val extraIcon = HudArea(headerLeft + 1200.0, 200.0, 130.0, 130.0)
    internal val portraitX = left.toDouble()

    private fun tabX(tab: SupportClass, isStory: Boolean) = headerLeft + when {
        // Story quests have one more tab, "recommended", as the first one
        isStory -> 180 + 121.5 * tab.ordinal

        else -> when (tab) {
            SupportClass.None, SupportClass.All -> 184.0
            SupportClass.Saber -> 320.0
            SupportClass.Archer -> 454.0
            SupportClass.Lancer -> 588.0
            SupportClass.Rider -> 724.0
            SupportClass.Caster -> 858.0
            SupportClass.Assassin -> 994.0
            SupportClass.Berserker -> 1130.0
            SupportClass.Extra -> 1264.0
            SupportClass.Mix -> 1402.0
        }
    }

    fun tab(tab: SupportClass, isStory: Boolean) = Location(tabX(tab, isStory).round(), TAB_Y.round())

    internal fun allIcon(isStory: Boolean) = HudArea(tabX(SupportClass.All, isStory) - 45, TAB_Y - 45, 90.0, 90.0)

    /** The arrows on a tab */
    internal fun arrows(tab: SupportClass, isStory: Boolean) = HudArea(tabX(tab, isStory) - 59, TAB_Y - 72, 56.0, 59.0)

    /** The arrows on the portrait that starts at [top] */
    internal fun arrows(top: Double) = HudArea(portraitX, top - 29, 45.0, 48.0)

    internal fun row(top: Double) = Location(left - 24 + 1015, (top + 160).round())

    /** Whether the row of this setup button is completely in the list, so that nothing hides its lower end */
    internal fun isInView(button: Double) = button - 33 + 177 > LIST_TOP && button + 254 + 68 <= LIST_BOTTOM

    private companion object {
        const val TAB_Y = 256.0
        const val LIST_TOP = 332.0
        const val LIST_BOTTOM = 332.0 + 1091.0
    }
}

/**
 * Reads who is in the support list.
 *
 * This is a port of `harness/support_pick.py` in FGAgent. Both have to read the same from the same picture. All pictures
 * of the screen are the game area at 720p, in color.
 *
 * @param digits "0" to "9" and "slash"
 * @param findServant by the name in the [FaceBook]
 */
class SupportListReader(
    private val faces: FaceBook,
    digits: Map<String, Pixels>,
    setupButton: Pixels,
    guestMark: Pixels,
    allIcon: Pixels,
    extraIcon: Pixels,
    private val findServant: (String) -> ServantInfo?,
) {
    private val glyphs = Glyphs((DIGITS + "slash").map { GrayImage.of(digits.getValue(it)) })
    private val setupButton = GrayImage.of(setupButton)
    private val guestMark = GrayImage.of(guestMark)
    private val allIcons = Icon(allIcon)
    private val extraIcons = Icon(extraIcon)

    /** The tabs of story quests are smaller, because there is one more of them. */
    private class Icon(picture: Pixels) {
        private val usual = GrayImage.of(picture)
        private val story = usual.resizeArea((usual.width * STORY_SCALE).round(), (usual.height * STORY_SCALE).round())

        fun score(screen: Pixels, area: HudArea, isStory: Boolean) =
            MatchTemplate(if (isStory) story else usual).findIn(screen.gray(area))?.score ?: 0.0
    }

    /** `false` while a dialog covers the tabs */
    fun areTabsVisible(screen: Pixels, layout: SupportListLayout) = listOf(false, true)
        .any { extraIcons.score(screen, layout.extraIcon, isStory = it) >= ICON_SIMILARITY }

    /** Whether the tabs are at the places that they have in story quests */
    fun hasStoryTabs(screen: Pixels, layout: SupportListLayout): Boolean {
        val (usual, story) = listOf(false, true).map { allIcons.score(screen, layout.allIcon(it), isStory = it) }

        return story >= ICON_SIMILARITY && story > usual
    }

    /** The classes that the game marks as good against the enemies of this quest, and not as bad too */
    fun goodClasses(screen: Pixels, layout: SupportListLayout): List<SupportClass> {
        val isStory = hasStoryTabs(screen, layout)

        return MARKED_CLASSES.filter { arrows(screen, layout.arrows(it, isStory)) == (true to false) }
    }

    /** The supports whose level can be read, from the top */
    fun read(screen: Pixels, layout: SupportListLayout): List<Support> {
        val others = tops(screen, layout.setupButtons, setupButton, BUTTON_SIMILARITY)
            .filter { layout.isInView(it) }
            .map { it - 33 to false }
        val guests = tops(screen, layout.guestMarks, guestMark, GUEST_SIMILARITY).map { it - 247 to true }
        val gray by lazy { GrayImage.of(screen) }

        return (others + guests).sortedBy { it.first }.mapNotNull { (top, isGuest) ->
            read(screen, gray, layout, top, isGuest)
        }
    }

    /** In script coordinates */
    private fun tops(screen: Pixels, area: HudArea, picture: GrayImage, similarity: Double) =
        screen.gray(area).findTops(picture, similarity, ROW_GAP).map { area.y + it / SCRIPT_TO_IMAGE }

    /** @param top of the portrait. It can be a little off, because the list stops anywhere. */
    private fun read(
        screen: Pixels,
        gray: GrayImage,
        layout: SupportListLayout,
        top: Double,
        isGuest: Boolean,
    ): Support? {
        val x = (layout.portraitX * SCRIPT_TO_TILE).round()
        val y = (top * SCRIPT_TO_TILE).round()
        val places = (-SEARCH..SEARCH).flatMap { dy -> (-1..1).map { dx -> dx to dy } }
        val face = faces.find(
            screen,
            places.map { (dx, dy) ->
                FaceBook.Area(
                    (x + dx + FACE_X) * TILE_TO_IMAGE,
                    (y + dy + FACE_Y) * TILE_TO_IMAGE,
                    FACE_WIDTH * TILE_TO_IMAGE,
                    FACE_HEIGHT * TILE_TO_IMAGE,
                )
            },
        )
        val isSure = face.score >= MIN_FACE && face.lead >= MIN_FACE_LEAD
        val seenAt = y + if (isSure) places[face.area].second else 0
        val level = (0..SEARCH).asSequence()
            .flatMap { sequenceOf(seenAt - it, seenAt + it) }
            .distinct()
            .firstNotNullOfOrNull { level(gray, x, it, isGuest) }
            ?: return null
        val (isGood, isBad) = arrows(screen, layout.arrows(top))

        return Support(
            layout.row(top),
            level,
            isGood,
            isBad,
            if (isSure) findServant(face.name) else null,
            isGuest,
        )
    }

    /** Whether there is an orange arrow and whether there is a blue one */
    private fun arrows(screen: Pixels, area: HudArea): Pair<Boolean, Boolean> {
        val crop = HsvCrop(screen, area)
        if (crop.h.isEmpty()) return false to false

        val hues = crop.h.filterIndexed { i, _ -> crop.s[i] > 170 && crop.v[i] > 180 }
        // The limits are in pixels of a 1080p screenshot
        val scale = area.width * 0.75 * area.height * 0.75 / crop.h.size

        return (hues.count { it in 5..20 } * scale >= MIN_ORANGE) to (hues.count { it in 92..105 } * scale >= MIN_BLUE)
    }

    /** Of "90/90", or of "18" as guests have it */
    private fun level(gray: GrayImage, x: Int, y: Int, isGuest: Boolean): Int? {
        val text = text(gray, x, y) ?: return null
        val parts = text.split('/')
        if (parts.any { it.isEmpty() || it[0] == '0' || it.length > 3 }) return null
        val level = parts[0].toInt()

        return when (parts.size) {
            1 -> level.takeIf { isGuest && it <= MAX_LEVEL }
            2 -> level.takeIf { it <= parts[1].toInt() && isHighestLevel(parts[1].toInt()) }
            else -> null
        }
    }

    /** Grails raise it by 5, and by 2 above 100. */
    private fun isHighestLevel(level: Int) =
        level <= MAX_LEVEL && (level == 1 || level % 5 == 0 || (level > 100 && level % 2 == 0))

    /**
     * The text that ends in the upper right corner of a portrait. `null` if a character could be two.
     *
     * @param x and [y] the upper left corner of the portrait, at the size at which the characters were cut out
     */
    private fun text(gray: GrayImage, x: Int, y: Int): String? {
        var text = ""
        for (i in 0 until MAX_LEVEL_TEXT) {
            val centerX = x + LEVEL_X - LEVEL_PITCH * i
            val centerY = y + LEVEL_Y
            val scores = DoubleArray(CHARACTERS.length)
            // Characters can be between two pixels
            for (dy in listOf(0.0, 0.5)) {
                for (dx in listOf(0.0, 0.5)) {
                    val look = gray.sample(
                        (centerX + dx - LOOK_WIDTH / 2 + 0.5) * TILE_TO_IMAGE - 0.5,
                        (centerY + dy - LOOK_HEIGHT / 2 + 0.5) * TILE_TO_IMAGE - 0.5,
                        TILE_TO_IMAGE,
                        LOOK_WIDTH,
                        LOOK_HEIGHT,
                    )
                    glyphs.match(look, LOOK_WIDTH / 2.0 - 0.5, LOOK_HEIGHT / 2.0 - 0.5)
                        .forEachIndexed { k, match -> scores[k] = max(scores[k], match.score) }
                }
            }
            val (first, second) = scores.withIndex().sortedByDescending { it.value }

            if (first.value < MIN_CHARACTER) break
            if (first.value - second.value < MIN_CHARACTER_LEAD) return null
            text = CHARACTERS[first.index] + text
        }

        return text.ifEmpty { null }
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5
        const val ICON_SIMILARITY = 0.80

        /** Size of the tabs in story quests, compared to the usual ones */
        const val STORY_SCALE = 0.9

        /** An arrow says something here */
        val MARKED_CLASSES = SupportClass.entries.filter { it in SupportClass.Saber..SupportClass.Berserker }

        const val BUTTON_SIMILARITY = 0.75

        /** The right ones scored 0.96, others 0.26 */
        const val GUEST_SIMILARITY = 0.80

        /** Between two rows, in pixels. They are 200 apart. */
        const val ROW_GAP = 60

        // An arrow has 77 to 138 orange or 119 to 254 blue pixels, but the light around the chosen tab up to 62 blue ones
        const val MIN_ORANGE = 35
        const val MIN_BLUE = 100

        // The characters and faces were measured on lists where a portrait is 184 pixels wide. That is so if the whole
        // screen is 805 pixels high.
        const val TILE_HEIGHT = 805.0
        const val SCRIPT_TO_TILE = TILE_HEIGHT / 1440
        const val TILE_TO_IMAGE = 720 / TILE_HEIGHT

        /** How far off a portrait may be */
        const val SEARCH = 4

        // The part of the face that no badge, number or star covers
        const val FACE_X = 3.9 + 24 * 1.38
        const val FACE_Y = 4.5 + 34 * 1.38
        const val FACE_WIDTH = 80 * 1.38
        const val FACE_HEIGHT = 58 * 1.38

        // The right servant scored 0.79 to 0.95, others at most 0.73, and at least 0.21 less than the right one
        const val MIN_FACE = 0.75
        const val MIN_FACE_LEAD = 0.12

        val DIGITS = List(10) { it.toString() }
        const val CHARACTERS = "0123456789/"
        const val MAX_LEVEL = 120

        /** "100/120" */
        const val MAX_LEVEL_TEXT = 7

        /** The middle of the last character, and how far it is to the next one */
        const val LEVEL_X = 165.0
        const val LEVEL_Y = 22.8
        const val LEVEL_PITCH = 13.95

        /** The part around a character that is looked at */
        const val LOOK_WIDTH = 33
        const val LOOK_HEIGHT = 35

        // The right ones scored 0.94 or more
        const val MIN_CHARACTER = 0.88
        const val MIN_CHARACTER_LEAD = 0.08
    }
}
