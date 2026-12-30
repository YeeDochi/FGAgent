package io.github.fate_grand_automata.scripts.fgagent

/** Pictures by which the scripts of Laplace know a screen or a button, apart from the `Images` of FGA. They lie beside those. */
enum class Marks(val file: String) {
    SupportAll("support_all.png"),
    SkillFrame("skill_frame.png"),
    SkillFrameLit("skill_frame_lit.png"),
    DialogClose("dialog_close.png"),
    SupportSmall("support_small.png"),
    BattleSpeedNormal("battle_speed_1.png"),
    BattleSpeedDouble("battle_speed_2.png"),
    StartQuestSmall("start_quest_small.png"),
    StartBattle("start_battle.png"),
    NoticeClose("notice_close.png"),
    NewsClose("news_close.png"),
    HelpClose("help_close.png"),
    StartQuestion("start_question.png"),
    StartSceneQuestion("start_scene_question.png"),
    StartYes("start_yes.png"),
    StopQuestion("stop_question.png"),
    AutoParty("auto_party.png"),
    ConfirmParty("confirm_party.png"),
    TouchScreen("touch_screen.png"),
    LoadingTips("loading_tips.png"),
    ToTitle("to_title.png"),
    TitleLink("title_link.png"),
    ContinueBattle("continue_battle.png"),
    WithdrawQuestion("withdraw_question.png"),
}
