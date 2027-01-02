package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCost
import io.github.fate_grand_automata.scripts.fgagent.growth.LORE
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels

/**
 * Pictures of FGA for the buttons of dialogs
 *
 * @param ok the Korean game says "결정" or "확인", even in the same dialog on the same day
 * @param close in news such as a new story
 */
class RaiseButtons(ok: List<Pixels>, close: Pixels) {
    private val ok = ok.map { FgaPicture(it, MIN_SCORE) }
    private val close = FgaPicture(close, MIN_SCORE)

    /** The last question before something is used up */
    internal fun isAsking(picture: MenuPicture) = ok.any { it.isIn(picture, OK_X, OK_Y) }

    internal fun isNews(picture: MenuPicture) = close.isIn(picture, CLOSE_X, CLOSE_Y)

    internal companion object {
        const val MIN_SCORE = 0.8
        val OK = Point(1264, 881)
        val CANCEL = Point(665, 881)
        val CLOSE_NEWS = Point(959, 843)
        private val OK_X = 1201..1328
        private val OK_Y = 844..918
        private val CLOSE_X = 875..1043
        private val CLOSE_Y = 814..871
    }
}

/**
 * Raises a servant: its level with the embers that the game recommends, a skill, or the highest level with an ascension. This
 * uses up what the account has, so nobody may call it unless the player has allowed that.
 *
 * @param useRecommended the picture of FGA for the button in the dialog about the recommended embers
 */
class RaiseWalk(
    screen: MenuScreen,
    readers: AccountReaders,
    private val buttons: RaiseButtons,
    useRecommended: Pixels,
) : AccountWalk(screen, readers, Account(), ScanReport()) {
    override val closesDialogs = false

    /** Whether nothing was done the last time because the whole list has no such card. A filter of the game may hide it. */
    var isMissing = false
        private set

    /**
     * Once, with up to 20 embers. Which ones may be used is what was last set in the dialog of the game.
     *
     * @param servant the collection number, and [level] = which of its cards
     * @return whether it was done. If not, nothing was used. Either that card is not in the list, because the account has
     * changed since it was read or a filter hides it, or the game did not ask what it should, for example without embers
     */
    fun raise(servant: Int, level: Int): Boolean {
        if (!open(MenuMark.EntryLevels, MenuMark.TitleLevels, ListLayout.Levels, servant, level)) return false
        val isDone = putInEmbers() && confirm(MenuMark.TitleLevels)
        if (!isDone) leaveNotice()

        return isDone
    }

    /** @return `false` if the game asks something else than usual, or says that there are none */
    private fun putInEmbers(): Boolean {
        tapFound(seen("The button for the recommended embers", enhance::recommended))
        steady { picture -> isOffering(picture).takeIf { it } } ?: return false
        tap(USE_RECOMMENDED)

        return look { picture -> isUncovered(picture).takeIf { it } } != null
    }

    /** Back to the servant, if there is only a window in the way that says why nothing was done. */
    private fun leaveNotice() {
        var wasTold = false
        look { picture ->
            when {
                buttons.isNews(picture) -> {
                    tap(RaiseButtons.CLOSE_NEWS)
                    wasTold = true
                }

                // Without embers, the dialog for them is still there below the news
                wasTold && isOffering(picture) -> tap(CLOSE_RECOMMENDED)
            }

            isUncovered(picture).takeIf { it }
        } ?: throw ScreenLostException("An unknown question covers the servant. Nothing more is tapped")
    }

    private fun isOffering(picture: MenuPicture) = recommendedEmbers.isIn(picture, USE_X, USE_Y)

    /** The last question hides the button for the recommended embers on both shapes of screen. The others may be smaller. */
    private fun isUncovered(picture: MenuPicture) = enhance.recommended(picture) != null &&
        !isOffering(picture) && !buttons.isAsking(picture) && !buttons.isNews(picture)

    /**
     * Right after [raise], from the screen where it ends. That takes seconds, and to read the account again takes two minutes.
     *
     * @param level that it had before
     * @return the level that it has now, and the QP that are left. `null` if no card of this servant is above that level
     */
    fun raised(servant: Int, level: Int): Pair<Int, Long>? {
        val qp = qp()
        openServants(MenuMark.TitleLevels, ListLayout.Levels)
        var now: Int? = null
        ListScroller(screen, readers.lists, ListLayout.Levels, ::uncover).forEachPage { _, picture ->
            now = readers.lists.read(picture, ListLayout.Levels)
                .filter { it.card?.number == servant && !it.isMaterial }
                .mapNotNull { it.level }
                .filter { it > level }
                .maxOrNull()

            now == null
        }

        return now?.let { it to qp }
    }

    /**
     * One level of a skill. The game says how much QP it wants before it takes anything. Only if that is what [cost] says, and
     * if it is this skill that shines, the right thing is on the screen.
     *
     * @param level which of the servant's cards
     * @param skill from 1
     * @return whether it was done. If not, nothing was taken
     */
    fun raiseSkill(servant: Int, level: Int, skill: Int, cost: GrowthCost): Boolean {
        checkCost(cost)
        if (!open(MenuMark.EntrySkills, MenuMark.TitleSkills, ListLayout.Skills, servant, level)) return false
        repeat(MAX_CHOICES) {
            val (picture, skills) = seen("The list of skills") { shown -> enhance.skills(shown)?.let { shown to it } }
            if (chosen(picture, skills) == skill) return pay(MenuMark.TitleSkills, cost)
            tapFound(skills[skill - 1])
        }

        throw ScreenLostException("Skill $skill was not chosen. Nothing more is tapped")
    }

    /** @return like that of [raiseSkill] */
    fun ascend(servant: Int, level: Int, cost: GrowthCost): Boolean {
        checkCost(cost)
        if (!open(MenuMark.EntryAscension, MenuMark.TitleAscension, ListLayout.Levels, servant, level)) return false

        return pay(MenuMark.TitleAscension, cost)
    }

    private fun checkCost(cost: GrowthCost) {
        require(LORE !in cost.items) { "Crystallized Lore is never used" }
    }

    private val enhance = readers.enhance
    private val recommendedEmbers = FgaPicture(useRecommended, RaiseButtons.MIN_SCORE)

    /** The skill whose icon has a blue edge, from 1. The game chooses the first one by itself. */
    private fun chosen(picture: MenuPicture, skills: List<Point>) = skills.indices.filter { i ->
        val (x, y) = skills[i]
        val edges = listOf(-GLOW, GLOW).flatMap { picture.hsv(x + it..x + it, y - 60..y + 59) }

        edges.map { it.second }.average() >= MIN_GLOW
    }.singleOrNull()?.plus(1)

    private fun pay(title: MenuMark, cost: GrowthCost): Boolean {
        steady { picture -> readers.neededQp(picture)?.takeIf { it == cost.qp } } ?: return false
        val before = qp()

        return confirm(title) && before - qp() == cost.qp.toLong()
    }

    /** @return `false` if nothing was used, because the game did not ask or did not take the answer */
    private fun confirm(title: MenuMark): Boolean {
        tapFound(seen("The button that raises", enhance::button))
        // Otherwise something is missing
        if (!isSoonAsked(buttons)) return false
        tap(RaiseButtons.OK)
        leaveResult(title, buttons)
        // The title stays in view above it
        if (!buttons.isAsking(shot())) return true
        tap(RaiseButtons.CANCEL)

        return false
    }

    /** @return whether this card is on the screen that raises it now */
    private fun open(entry: MenuMark, title: MenuMark, layout: ListLayout, servant: Int, level: Int): Boolean {
        isMissing = false
        // Always through the menu: a list to choose from has the title of its screen
        toMenu(MenuMark.TitleEnhance, ENHANCE)
        openEntry(entry)
        openServants(title, layout)
        arrange(title, ENHANCE_SORTING, MenuMark.HighestFirst)

        return choose(title, layout, servant, level)
    }

    private fun choose(title: MenuMark, layout: ListLayout, servant: Int, level: Int): Boolean {
        var isSeen = false
        var isFound = false
        ListScroller(screen, readers.lists, layout, ::uncover).forEachPage { _, picture ->
            val cards = readers.lists.read(picture, layout)
                .filter { it.card?.number == servant && !it.isMaterial && it.level == level }
            if (cards.isNotEmpty()) isSeen = true
            val card = cards.firstOrNull { !it.isDark }
            if (card != null) {
                screen.tap(
                    ((card.x + CARD_WIDTH / 2.0) * layout.zoom).round(),
                    ((card.y + CARD_HEIGHT / 2.0) * layout.zoom).round(),
                )
                isFound = true
            }

            !isFound
        }
        isMissing = !isSeen
        if (isFound) waitForServant(title, layout)

        return isFound
    }

    /** The screen behind the list, with a servant on it. Nothing may be tapped there before. */
    private fun waitForServant(title: MenuMark, layout: ListLayout) {
        repeat(LOOKS) {
            screen.wait(LOOK_WAIT)
            val picture = shot()
            if (
                picture.shows(title) &&
                !menus.isAt(picture, MenuWord.NoServant, screen.stage.x(NO_SERVANT), NO_SERVANT.y) &&
                readers.lists.findTiles(picture, layout).isEmpty()
            ) {
                return
            }
        }

        throw ScreenLostException("The servant was not chosen. Nothing more is tapped")
    }

    private companion object {
        const val CARD_WIDTH = 184
        const val CARD_HEIGHT = 201

        /** In the dialog about the recommended embers, which stands in the middle of every screen */
        val USE_RECOMMENDED = Point(1260, 947)
        val CLOSE_RECOMMENDED = Point(660, 947)

        /** Where FGA looks for the word on it. The other dialogs here have their buttons further up. */
        val USE_X = 1147..1372
        val USE_Y = 903..989
        const val MAX_CHOICES = 3

        /** From the middle of an icon to its edge, and the saturation there: 130 if it is chosen, others up to 22 */
        const val GLOW = 92
        const val MIN_GLOW = 80
    }
}
