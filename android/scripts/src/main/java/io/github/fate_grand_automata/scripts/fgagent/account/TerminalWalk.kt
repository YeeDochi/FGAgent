package io.github.fate_grand_automata.scripts.fgagent.account

/** To the Terminal, from any screen of the menus that is known here */
class TerminalWalk(screen: MenuScreen, menus: MenuFinder) : MenuWalk(screen, menus) {
    fun open() = toMenu(MenuMark.TitleTerminal, TERMINAL)
}
