"""Reading the list of items, drawn from the pictures and digits of the harness."""
import cv2
import numpy as np
import pytest

from harness import item_list
from harness.account_scan import ScanError
from harness.battle_ocr import read_count
from harness.item_list import Item, join, merge_resources, read_items, scan_items
from harness.vision import ASSETS

PITCH = 216
BAG = [("sq_fragment", 18), ("mana_prism", 1316), ("silver_apple", 46), ("golden_apple", 165), ("skill_red_archer", 2),
       ("skill_red_caster", 7), ("bone", 33), ("proof", 43), ("dust", 116), ("grail", 27), ("lore", 80), ("medal", 9),
       ("heart", 5), ("teapot", 6), ("teapot", 30)]


def asset(name, flag=cv2.IMREAD_COLOR):
    return cv2.imdecode(np.frombuffer((ASSETS / name).read_bytes(), np.uint8), flag)


def write_number(image, text, x, y):
    """`x`, `y`: the middle of the last digit."""
    place = 0
    for char in reversed(text):
        if char == ",":
            continue
        digit = asset(f"item_digits/{char}.png", 0)
        h, w = digit.shape
        left, top = round(x - 20.25 * place - 11 * (place // 3)) - w // 2, y - h // 2
        part = image[top : top + h, left : left + w]
        part[digit > 0] = digit[digit > 0][:, None]
        place += 1


class ListPhone:
    """The list of items. `moves`: how far each swipe gets, in rows; afterwards as far as it should. Like the game, it takes no
    swipe that does not begin on a card."""

    def __init__(self, bag=BAG, moves=(), unknown=(), bar=True, y=0, bar_works=True, short=0):
        self.bar_works, self.dragged, self.short = bar_works, 0, short  # `short`: pixels that the bar stays away from its end
        self.bag, self.moves, self.unknown, self.y, self.swipes, self.bar = bag, list(moves), unknown, y, 0, bar
        self.longest = max(0, PITCH * ((len(bag) + 1) // 2) - 900)

    def handle(self):
        return round(849 * 900 / (900 + self.longest))

    def screenshot(self):
        image = np.full((1080 + 2 * PITCH, 1920, 3), (150, 110, 60), np.uint8)
        for n, (key, count) in enumerate(self.bag):
            x, y = item_list.COLUMNS[n % 2], 178 + PITCH * (n // 2) - self.y
            if not 0 <= y < 1080:
                continue
            picture = cv2.resize(np.random.default_rng(n).integers(0, 255, (6, 6, 3), np.uint8), (156, 156))
            if key not in self.unknown:
                picture = cv2.resize(asset(f"items/{key}.png"), None, fx=1.86, fy=1.86, interpolation=cv2.INTER_CUBIC)
            h, w = picture.shape[:2]
            top, left = y + 88 - h // 2, x + 86 - w // 2
            image[top : top + h, left : left + w] = picture
            label = asset("account/item_label.png", 0)
            image[y + 84 : y + 84 + label.shape[0], x + 208 : x + 208 + label.shape[1]] = label[:, :, None]
            write_number(image, f"{count:,}", x + 551, y + 137)
        image[:140] = 200
        if self.bar:
            first, last = item_list.LIST.bar_y
            size = self.handle()
            top = first + round((last - self.short - first - size) * (self.y / self.longest if self.longest else 0))
            image[first : last, 1866:1890] = 40
            image[top : top + size, 1866:1890] = 230
        return image[:1080]

    def swipe(self, x1, y1, x2, y2, ms):
        self.swipes += 1
        if x1 > 1860:
            self.dragged += 1
            if self.bar_works:
                size = self.handle()
                self.y = min(max(0, self.y + round((y2 - y1) * self.longest / (849 - size))), self.longest)
            return
        tops = [(item_list.COLUMNS[n % 2], 178 + PITCH * (n // 2) - self.y) for n in range(len(self.bag))]
        if not any(x <= x1 <= x + 640 and y <= y1 <= y + item_list.CARD_H for x, y in tops):
            return
        rows = self.moves.pop(0) if self.moves else 2
        self.y = min(max(0, self.y + round(rows * PITCH) * (1 if y1 > y2 else -1)), self.longest)


def scan(phone):
    return [(i.key, i.count) for i in scan_items(phone, lambda s: None)]


@pytest.mark.parametrize("n", [0, 7, 10, 999, 1000, 23456, 149872840])
def test_numbers(n):
    image = np.full((60, 400, 3), 90, np.uint8)
    write_number(image, f"{n:,}", 370, 30)
    assert read_count(image[:, :, 0], 370, 30) == n


def test_a_number_that_is_not_certain_is_not_read():
    image = np.full((60, 400, 3), 90, np.uint8)
    assert read_count(image[:, :, 0], 370, 30) is None
    write_number(image, "58", 370, 30)
    image[30:48, 340:390] = 90  # half covered
    assert read_count(image[:, :, 0], 370, 30) is None


def test_all_items_are_read_even_if_a_swipe_is_ignored():
    assert scan(ListPhone()) == BAG
    assert scan(ListPhone(moves=[0, 1.4, 0, 0.6])) == BAG
    assert scan(ListPhone(moves=[1.4, 0, 0, 0, 1])) == BAG  # the scroll bar shows that this is not the end
    assert scan(ListPhone(BAG[:3])) == BAG[:3]
    assert scan(ListPhone(y=500, moves=[0, 0, 1])) == BAG  # it was not at the top
    assert scan(ListPhone(bar=False, moves=[0, 1.4])) == BAG and scan(ListPhone(BAG[:3], bar=False)) == BAG[:3]
    with pytest.raises(ScanError, match="not its end"):
        scan(ListPhone(moves=[1] + [0] * 9, bar_works=False))


@pytest.mark.parametrize("y", [0, 500])
def test_the_scroll_bar_helps_if_the_game_takes_no_swipes_any_more(y):
    phone = ListPhone(moves=[1, *[0] * 90], y=y)
    assert scan(phone) == BAG and phone.dragged
    phone = ListPhone(y=y)
    assert scan(phone) == BAG and not phone.dragged


def test_it_goes_back_if_it_came_too_far():
    assert scan(ListPhone(moves=[4])) == BAG and scan(ListPhone(moves=[1, 4, 1, 3.9])) == BAG


def test_the_end_is_found_if_the_scroll_bar_ends_higher():
    for moves in (), (2, *[0] * 50):  # the game may also take no more swipes there
        phone = ListPhone(short=25, moves=moves)
        assert scan(phone) == BAG and phone.swipes < 20


def test_a_page_without_a_scroll_bar_is_the_whole_list():
    phone = ListPhone(BAG[:6], bar=False)
    assert scan(phone) == BAG[:6] and phone.swipes < 6
    with pytest.raises(ScanError, match="not its end"):  # nobody knows whether this one goes on
        scan(ListPhone(bar=False, moves=(2, *[0] * 50)))


def test_a_list_that_moves_late_is_not_swiped_again():
    """The game hung: at first it looks as if the swipe did nothing."""
    waits = []
    phone = ListPhone()
    show, swipe, late = phone.screenshot, phone.swipe, []
    phone.swipe = lambda *a: late.append(a)

    def sleep(seconds):
        waits.append(seconds)
        if seconds == item_list.LATE_S and late:
            swipe(*late.pop())

    phone.screenshot = show
    assert [(i.key, i.count) for i in scan_items(phone, sleep)] == BAG and not late
    assert not phone.dragged and phone.swipes == waits.count(item_list.LATE_S)


def test_nothing_is_skipped_silently():
    with pytest.raises(ScanError, match="skipped"):
        scan(ListPhone(BAG * 2, moves=[4] * 90))


def test_an_item_without_a_picture_is_counted():
    items = scan_items(ListPhone(unknown=("grail",)), lambda s: None)
    assert [(i.key, i.count) for i in items] == [("" if k == "grail" else k, n) for k, n in BAG]


def test_no_list_and_an_unreadable_number_are_refused():
    phone = ListPhone()
    phone.bag = []
    with pytest.raises(ScanError, match="not there"):
        scan(phone)
    image = ListPhone().screenshot()
    image[178 + 125 : 178 + 135, 700:900] = 60
    with pytest.raises(ScanError, match="성정편 cannot be read"):
        read_items(image)


def item(key, count, seed=0):
    return Item(key, key, count, np.random.default_rng(seed).integers(0, 255, (170, 172, 3), np.uint8))


def test_pages_that_contradict_each_other_are_refused():
    a, b, c = (item(k, n) for k, n in (("a", 1), ("b", 2), ("c", 3)))
    assert join([a, b], [b, c]) == [a, b, c] and join([a, b], [a, b]) == [a, b]
    with pytest.raises(ScanError, match="two ways: 2 and 5"):
        join([a, b], [item("b", 5), c])


def test_resources_in_the_roster():
    bag = [item("golden_apple", 165), item("teapot", 6), item("teapot", 30)]
    roster = merge_resources({"servants": [], "_items": ["old"]}, 5, bag)
    assert roster["_resources"] == {"qp": 5, "apples": {"gold": 165, "silver": 0, "cobalt": 0, "bronze": 0}}
    assert [i["count"] for i in roster["_items"]] == [165, 6, 30]
    # an item without a name could be the other kinds of apples
    assert merge_resources({}, 5, [*bag, item("", 3)])["_resources"]["apples"] == {"gold": 165}
