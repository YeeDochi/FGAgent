package io.github.fate_grand_automata.scripts.enums

enum class ScriptModeEnum {
    Battle,

    /** Our own: the model plays the battle that is on the screen */
    AiBattle,

    /** Our own: the model plays the main story from here on */
    AiStory,

    /** Our own: reads what the player has from the lists of the game */
    AiAccount,

    /** Our own: puts the recommended party into a party of the game */
    AiParty,
    FP,
    Lottery,
    PresentBox,
    SupportImageMaker,
    CEBomb,
    ServantLevel,
    Skill,
}
