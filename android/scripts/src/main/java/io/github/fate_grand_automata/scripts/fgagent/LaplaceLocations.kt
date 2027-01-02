package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.locations.IScriptAreaTransforms
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** Where the scripts of Laplace look and tap, apart from the places that FGA knows. */
@ScriptScope
class LaplaceLocations @Inject constructor(transforms: IScriptAreaTransforms) :
    IScriptAreaTransforms by transforms {
    /** The Close button is on the same line as the Repeat button */
    fun continueCloseClick(repeat: Region) = Location(-394, repeat.center.y).xFromCenter()

    /** The only button of a notice over the Terminal, e.g. for a login bonus. Only measured on the Korean server. */
    val noticeCloseRegion = Region(-270, 1050, 540, 190).xFromCenter()

    /** The same button of a larger window, which says what a quest wants of the party */
    val rulesCloseRegion = Region(-270, 1110, 540, 230).xFromCenter()

    /** The black X of the news, which open by themselves once a day. Only measured on the Korean server. */
    val newsCloseRegion = Region(-520, 0, 500, 200).xFromRight()

    /** The X of an explanation, which most screens show the first time they are opened. Wide screens have it further inside. */
    val helpCloseRegion = Region(-460, 20, 450, 95).xFromRight()

    /**
     * Where the game asks whether to start a quest whose party is only chosen right before its battle, or one without a battle.
     * What it says about that is above, so the question can be higher or lower. Only measured on the Korean server, like its button.
     */
    val startQuestionRegion = Region(-460, 600, 920, 460).xFromCenter()
    val startYesRegion = Region(130, 1050, 540, 160).xFromCenter()

    /** Whether the game may put together a party for a quest that has rules for it. The button on the right does that. */
    val autoPartyRegion = Region(-360, 60, 720, 180).xFromCenter()
    val autoPartyClick = Location(573, 1205).xFromCenter()

    /**
     * The words on that button. The window is higher if it was opened with the button of [autoPartyButtonRegion]. The button on the
     * left has the same words, and more.
     */
    val autoPartyYesRegion = Region(330, 1040, 520, 240).xFromCenter()

    /** The button below a party that lets the game put one together */
    val autoPartyButtonRegion = Region(-960, 1220, 420, 200).xFromCenter()

    /** Whether to leave a quest after its first scene, before the battle */
    val stopQuestionRegion = Region(-560, 480, 1120, 200).xFromCenter()
    val stopYesClick = Location(400, 1096).xFromCenter()

    /** Where the game asks for a tap anywhere: on its title, and when a servant got something new in the story */
    val touchScreenRegion = Region(-200, 1270, 640, 150).xFromCenter()

    /** The word Touch over an arrow to the first support, while the game accepts nobody else */
    val touchGuestRegion = Region(-220, 150, 440, 130).xFromCenter()

    /** The word TIPS on the screen that is shown while the game loads */
    val loadingTipsRegion = Region(-200, 300, 416, 172).xFromCenter()

    /** Where the game says that it goes to its title, e.g. for new data. It has one button. Only measured on the Korean server */
    val toTitleRegion = Region(-700, 560, 1400, 300).xFromCenter()
    val toTitleClick = Location(0, 1127).xFromCenter()

    /** On the title, after the game was closed in a battle: whether to go on with it. The other button gives the AP back. */
    val continueBattleRegion = Region(-360, 170, 720, 160).xFromCenter()
    val continueBattleClick = Location(400, 1104).xFromCenter()

    /** The buttons on the title of the game, at its lower left end. A tap anywhere else starts the game. */
    val titleLinkRegion = Region(0, 1180, 900, 220)

    /** Closes a quest list and leaves a map. On the Terminal, it opens the news. */
    val menuBackClick = Location(184 + edge, 87)

    /** Around the button on the party screen, which is smaller for some quests. What wants to tap it should tap where it found it. */
    val startQuestRegion = Region(-900, 1140, 900, 300).xFromRight()

    /** Around the BATTLE SPEED button, wherever the shape of the screen puts it */
    val speedRegion = Region(-660, 30, 560, 200).xFromRight()

    /** Another tab of the dialog with the details of a servant. It lists the buffs. */
    val servantDetailsBuffsClick = Location(-100, 140).xFromCenter()

    /** In the middle of the list of buffs, whoever they belong to */
    val buffListSwipeFrom = Location(0, 1080).xFromCenter()
}
