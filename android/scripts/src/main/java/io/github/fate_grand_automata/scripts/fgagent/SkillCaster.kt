package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.hud.BattleHudLayout
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.OrderChangeMember
import io.github.fate_grand_automata.scripts.models.ServantTarget
import io.github.fate_grand_automata.scripts.models.Skill
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.math.abs
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * Taps skills and answers what they ask.
 *
 * Unlike FGA's `Caster`, it checks what the game made of it, because a model can't go on with a wrong idea of the battle.
 */
@ScriptScope
class SkillCaster @Inject constructor(
    api: HarnessApi,
    private val frontLine: FrontLine,
    private val hud: BattleHudReader,
) : HarnessApi by api {
    /** Dialogs that a skill can open. The Attack button can stay visible behind them. */
    private enum class Dialog {
        /** Allies or NP cards */
        Portraits,

        /** Text */
        Buttons,
    }

    /**
     * Whether the game has asked before using a skill. That it did not ask once is not remembered: the question may only have
     * been late.
     */
    private var asksToConfirm = false

    fun isIdle() = images[Images.BattleScreen] in locations.battle.screenCheckRegion

    /** @return `false` if the skill had to be cancelled */
    fun useSkill(skill: Skill.Servant, target: Int?, choice: SkillChoice?): Boolean =
        cast(locations.battle.locate(skill), target, choice)

    /** @return `false` if it could not be used */
    fun useMasterSkill(skill: Skill.Master, target: Int?): Boolean {
        openMasterMenu()

        val isUsed = try {
            cast(locations.battle.master.locate(skill), target, choice = null)
        } catch (_: ScreenLostException) {
            false
        }
        if (!isUsed) backToBattle()

        return isUsed
    }

    /** @param target slot of the ally. @return `false` if it could not be used, and then none is gone */
    fun useCommandSpell(spell: AiAction.Spell, target: Int): Boolean {
        val label = locations.battle.master.commandSpellSearchRegion.find(images[Images.CommandSpell]) ?: return false
        Location(label.region.x, SPELL_ICON_Y).click()

        // The list and the window for the ally have the same close button. In between the game asks whether to use it, always
        val isAsked = waitForDialog(Dialog.Portraits) && run {
            POLL.wait()
            when (spell) {
                AiAction.Spell.NobleGauge -> locations.battle.master.locate(Skill.CommandSpell.NpCharge)
                AiAction.Spell.FullHp -> FULL_HP.xFromCenter()
            }.click()

            locations.battle.master.cancelCommandSpellRegion.exists(images[Images.Cancel], 2.seconds)
        }
        if (!isAsked) {
            backToBattle()
            return false
        }
        locations.battle.skillOkClick.click()
        locations.battle.master.cancelCommandSpellRegion.waitVanish(images[Images.Cancel], 2.seconds)

        val isUsed = try {
            waitForDialog(Dialog.Portraits) && answer(portrait(target))
        } catch (_: ScreenLostException) {
            false
        }
        if (!isUsed) backToBattle()

        return isUsed
    }

    private fun answer(ally: ServantTarget): Boolean {
        val portrait = locations.battle.locate(ally)
        prefs.skillDelay.wait()
        portrait?.click()

        return finish(portrait)
    }

    /** @return `false` if [slot] still shows the same servant afterwards */
    fun changeOrder(slot: FieldSlot, back: Int): Boolean {
        openMasterMenu()
        locations.battle.master.locate(Skill.Master.C).click()
        confirm()
        300.milliseconds.wait()

        // Skills open dialogs with a close button where the swap window, which is wider, has its contents
        if (dialog() == null) {
            locations.battle.locate(OrderChangeMember.Starting.list[slot.index]).click()
            locations.battle.locate(OrderChangeMember.Sub.list[back]).click()
            300.milliseconds.wait()
            locations.battle.orderChangeOkClick.click()
            300.milliseconds.wait()
            locations.battle.extraInfoWindowCloseClick.click()

            waitForAttackButtonToVanish()
            if (waitForBattle(ANIMATION_TIMEOUT)) waitUntilSettled() else backToBattle()
            prefs.waitAfterOrderChange.wait()

            // Nothing on the way there shows that a swap has worked, and the screen may be slow to show the new one
            repeat(3) {
                if (frontLine.isSwapped(slot, back)) return true
                500.milliseconds.wait()
            }
        }
        backToBattle()

        return false
    }

    fun waitForBattle(timeout: Duration = 5.seconds) =
        locations.battle.screenCheckRegion.exists(images[Images.BattleScreen], timeout)

    /** Short animations may never be seen, so nobody can rely on it. */
    private fun waitForAttackButtonToVanish() =
        locations.battle.screenCheckRegion.waitVanish(images[Images.BattleScreen], 2.seconds)

    private fun openMasterMenu() {
        locations.battle.master.masterSkillOpenClick.click()
        1.5.seconds.wait()
    }

    private fun confirm() {
        asksToConfirm = asksToConfirm ||
            locations.battle.skillUseRegion.exists(images[Images.SkillUse], 500.milliseconds)

        if (asksToConfirm) locations.battle.skillOkClick.click()
    }

    private fun dialog(): Dialog? {
        val closeButton = CLOSE_BUTTON_REGION.xFromCenter().find(pictures[Marks.DialogClose])?.region ?: return null

        return if (closeButton.center.y < CLOSE_BUTTON_LIMIT) Dialog.Portraits else Dialog.Buttons
    }

    private fun Region.xFromCenter() = with(locations) { this@xFromCenter.xFromCenter() }

    private fun Location.xFromCenter() = with(locations) { this@xFromCenter.xFromCenter() }

    private fun waitForDialog(dialog: Dialog): Boolean {
        val start = TimeSource.Monotonic.markNow()
        while (dialog() != dialog) {
            if (start.elapsedNow() >= 2.seconds) return false
            POLL.wait()
        }

        return true
    }

    /** Taps a skill and answers its dialogs. */
    private fun cast(button: Location, target: Int?, choice: SkillChoice?): Boolean {
        button.click()
        confirm()

        val option = choice?.let { choose(it) }
        // What to tap if a dialog with portraits stays open
        var answer = option?.takeIf { choice.asksForNp }
        if (target != null) {
            answer = locations.battle.locate(portrait(target))
            // The question for the ally comes after the choice, unless that option was greyed out. That is handled below.
            if (option == null || waitForDialog(Dialog.Portraits)) {
                prefs.skillDelay.wait()
                answer?.click()
            }
        }

        return finish(answer)
    }

    /** Once everything was answered. @param answer what to tap if a dialog with portraits stays open */
    private fun finish(answer: Location?): Boolean {
        // Closes the notice about a cooldown, and speeds up the animation
        locations.battle.extraInfoWindowCloseClick.click()

        val retried = mutableSetOf<Dialog>()
        while (true) {
            val open = waitForCast() ?: return true
            if (!retried.add(open) || (open == Dialog.Portraits && answer == null)) {
                return cancel(open)
            }
            if (open == Dialog.Buttons) {
                talk.say("The skill still asks for something. Taking the first option")
                FIRST_BUTTON.xFromCenter().click()
            } else {
                answer?.click()
            }
        }
    }

    private fun cancel(open: Dialog): Boolean {
        talk.say("Cancelling a skill that asks for something unknown")
        if (!closeAll(open)) throw ScreenLostException("A dialog of a skill could not be closed")

        return false
    }

    /**
     * Behind a question can be the one whether to use the skill, which has a close button too.
     *
     * @return whether the battle screen is back
     */
    private fun closeAll(first: Dialog): Boolean {
        var open = first
        repeat(MOST_CLOSES) {
            close(open)
            open = waitForCast() ?: return true
        }

        return false
    }

    private fun close(dialog: Dialog) {
        val found = CLOSE_BUTTON_REGION.xFromCenter().find(pictures[Marks.DialogClose])?.region?.center
        val target = found ?: when (dialog) {
            Dialog.Portraits -> CLOSE_PORTRAITS
            Dialog.Buttons -> CLOSE_BUTTONS
        }.xFromCenter()
        target.click()
    }

    /** @return where the option is, or `null` if the skill has nothing to choose here. Some need an upgrade first. */
    private fun choose(choice: SkillChoice): Location? {
        val target = choice.target ?: return null
        if (!waitForDialog(if (choice.asksForNp) Dialog.Portraits else Dialog.Buttons)) {
            talk.say("The skill has nothing to choose")
            return null
        }
        // Until it has finished opening
        POLL.wait()

        return locations.battle.locate(target)?.also { it.click() }
    }

    /** With fewer than three servants, their portraits are closer to the middle. */
    private fun portrait(slot: Int): ServantTarget {
        val standing = frontLine.standing.map { it.index }

        return when (standing.size) {
            0, 1 -> ServantTarget.B
            2 -> if (slot == standing[0]) ServantTarget.Left else ServantTarget.Right
            else -> listOf(ServantTarget.A, ServantTarget.B, ServantTarget.C)[slot]
        }
    }

    /** @return `null` once the battle screen is back, or a dialog that stays open */
    private fun waitForCast(): Dialog? {
        waitForAttackButtonToVanish()

        val start = TimeSource.Monotonic.markNow()
        var seen: Dialog? = null
        var since = start
        while (true) {
            val (dialog, isIdle) = useSameSnapIn { dialog() to isIdle() }
            if (dialog == null && isIdle) {
                waitUntilSettled()
                return null
            }
            if (dialog != seen) {
                seen = dialog
                since = TimeSource.Monotonic.markNow()
            } else if (dialog != null && since.elapsedNow() >= NOT_FADING) {
                return dialog
            }
            if (start.elapsedNow() >= ANIMATION_TIMEOUT) {
                throw ScreenLostException("The battle screen did not come back after a skill")
            }
            POLL.wait()
        }
    }

    /** The buttons fade in after an animation. Until that is over, skills that are ready look as dark as used ones. */
    private fun waitUntilSettled() {
        var before = attackButtonBrightness()
        repeat(SETTLE_LOOKS) {
            100.milliseconds.wait()
            val now = attackButtonBrightness()
            if (abs(now - before) <= 1) return
            before = now
        }
    }

    private fun attackButtonBrightness() = (ATTACK_FACE + hud.layout.attackButton)
        .getPattern("Attack button")
        .use { GrayImage.of(it.pixels()).mean() }

    /** Closes what a failed master skill has left open. */
    private fun backToBattle() {
        dialog()?.let { close(it) }
        locations.battle.extraInfoWindowCloseClick.click()

        val open = waitForCast() ?: return
        if (!closeAll(open)) throw ScreenLostException("The battle screen did not come back after a master skill")
    }

    private companion object {
        val POLL = 300.milliseconds

        /** Transformations and slow emulators need far longer than a normal skill. */
        val ANIMATION_TIMEOUT = 20.seconds
        val NOT_FADING = 700.milliseconds

        const val SETTLE_LOOKS = 10

        /** Two can lie on each other, and a tap can be lost */
        const val MOST_CLOSES = 3

        /** An even part of the Attack button above its text, from [BattleHudLayout.attackButton] */
        val ATTACK_FACE = Region(-100, -104, 147, 67)

        // From the middle of the screen
        val CLOSE_BUTTON_REGION = Region(820, 200, 220, 260)
        val CLOSE_PORTRAITS = Location(916, 302)
        val CLOSE_BUTTONS = Location(938, 360)

        /** Between the two places where the close button can be */
        const val CLOSE_BUTTON_LIMIT = 331

        /** The label is below the icon, which opens the list */
        const val SPELL_ICON_Y = 150

        /** The second one of the list, below that for NP */
        val FULL_HP = Location(0, 1020)

        /** Lies on the first option, no matter if there are two or three */
        val FIRST_BUTTON = Location(-150, 880)
    }
}
