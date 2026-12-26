"""Goes to a screen of the menus by its name, from any other one, and to a servant on the screens that raise one.

Every step looks at the screen first, so it does not matter where it starts, and it stops where it does not know its way.
Nothing here presses a button that enhances, sells or uses something.

All positions are pixels of a 1920x1080 screen, measured on the Korean server.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .account_walk import (
    BY_LEVEL, DIRECTION, ENHANCE, FORMATION, LOOK_S, LOOKS, MY_ROOM, NO_SERVANT, TERMINAL, AccountWalk, find, shows,
)
from .executor import ScreenLost
from .list_scroll import ListScroller
from .party_setup import servant_number
from .spirit_list import APPEND_LIST, SKILL_LIST, TILE_H, TILE_W, Layout, Tile, find_tiles, read_page, tile_view

# To choose a servant for enhancement or ascension. A bonus of the day is written over the portrait
LEVEL_LIST = replace(SKILL_LIST, skills=0, covered=(60, 114))


@dataclass(frozen=True)
class Screen:
    title: str
    menu: str  # title of the menu that leads there, or the same
    icon: tuple[int, int]  # of that menu in the menu bar
    entry: str | None = None
    servants: Layout | None = None  # the list of a screen that raises a servant


SCREENS: dict[str, Screen] = {
    "terminal": Screen("title_terminal", "title_terminal", TERMINAL),
    "formation": Screen("title_formation", "title_formation", FORMATION),
    "enhance": Screen("title_enhance", "title_enhance", ENHANCE),
    "my_room": Screen("title_my_room", "title_my_room", MY_ROOM),
    "items": Screen("title_items", "title_my_room", MY_ROOM, "entry_items"),
    "spirit_origins": Screen("title_card", "title_formation", FORMATION),
    "servant_level": Screen("title_level", "title_enhance", ENHANCE, "entry_level", LEVEL_LIST),
    "servant_ascension": Screen("title_ascension", "title_enhance", ENHANCE, "entry_ascension", LEVEL_LIST),
    "servant_skill": Screen("title_skill", "title_enhance", ENHANCE, "entry_skill", SKILL_LIST),
    "servant_append": Screen("title_append", "title_enhance", ENHANCE, "entry_append", APPEND_LIST),
}
RAISING = tuple(name for name, s in SCREENS.items() if s.servants)


class NotInList(ScreenLost):
    """A servant was not in the list, which was seen to its end."""


class ScreenWalk(AccountWalk):
    closes_dialogs = False

    @staticmethod
    def check(name: str, servant: str | int | None = None, level: int | None = None) -> int | None:
        """The collection number of the servant. Raises ValueError if `open` could not be asked for this."""
        if servant is not None and SCREENS[name].servants is None:
            raise ValueError(f"No servant can be chosen on {name}, only on: {', '.join(RAISING)}")
        if level is not None and servant is None:
            raise ValueError("level says which card of a servant, so it needs one")
        return None if servant is None else servant_number(servant)

    def open(self, name: str, servant: str | int | None = None, level: int | None = None) -> dict[str, Any]:
        """Go there. With a `servant`, on one of RAISING, choose it too: the card with this level, or with the highest one."""
        screen, number = SCREENS[name], self.check(name, servant, level)
        if name == "spirit_origins":
            self._to_spirit_origins()
        else:
            # Always through the menu: a list to choose from has the title of its screen
            self._to_menu(screen.menu, screen.icon)
            if screen.entry:
                self._open_entry(screen.entry, screen.menu)
        self._wait_for(screen.title)
        if number is None:
            return {"screen": name}
        self._open_servants(screen.title, screen.servants)
        if level is None:
            level = self._highest(number, screen)
        card = self._find(number, level, screen.servants)
        layout = screen.servants
        self._tap((round((card.x + TILE_W / 2) * layout.zoom), round((card.y + TILE_H / 2) * layout.zoom)))
        self._chosen(screen)
        return {"screen": name, "servant": card.face.name, "level": card.level}

    def _highest(self, number: int, screen: Screen) -> int:
        """The highest level of a servant in the open list. The list is sorted for this and then put back as it was."""
        before = self._set_sorting(screen.title, BY_LEVEL)
        turned = self._direct("order_down")
        level = self._find(number, None, screen.servants).level
        if turned:
            self._tap(DIRECTION)
        if before != (BY_LEVEL, frozenset()):
            self._set_sorting(screen.title, *before)
        return level

    def _find(self, number: int, level: int | None, layout: Layout) -> Tile:
        """Scroll until the first card of the servant with this level is in view."""
        for page in ListScroller(self.device, layout, sleep=self._sleep, uncover=self._uncover).pages():
            for tile in read_page(page.image, None, layout=layout):
                if tile.face and tile.face.collection_no == number and not tile.is_material and level in (None, tile.level):
                    return tile
        raise NotInList(f"Servant No.{number}{f' with level {level}' if level else ''} is not in the list. A filter may hide it, "
                         "it may be raised as far as possible here, or the account has changed since it was read.")

    def _chosen(self, screen: Screen) -> None:
        """Wait for the screen behind the list, with a servant on it."""
        for _ in range(LOOKS):
            self._sleep(LOOK_S)
            image = self._shot()
            if (find(image, screen.title) and not shows(image, "no_servant", NO_SERVANT)
                    and not find_tiles(tile_view(image, screen.servants), screen.servants)):
                return
        raise ScreenLost("The servant was not chosen. Nothing more is tapped.")
