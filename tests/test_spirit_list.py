"""The reader of the Spirit Origin List, on drawn screens: no pictures of the game are needed."""
import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from harness import face_cache, spirit_list as sl
from harness.face_cache import Face
from harness.vision import ASSETS

NAMES = {"/": "slash", "-": "dash"}


def portrait(seed):
    rng = np.random.default_rng(seed)
    return cv2.resize(rng.integers(0, 255, (9, 9, 3), np.uint8), (128, 128), interpolation=cv2.INTER_CUBIC)


@pytest.fixture(scope="module")
def matcher(tmp_path_factory):
    folder, faces = tmp_path_factory.mktemp("faces"), []
    for number in range(1, 13):
        path = folder / f"{number}.png"
        cv2.imwrite(str(path), portrait(number))
        faces.append((Face(number, f"S{number}", "saber", 5 if number != 1 else 3, path.name), path))
    return sl.FaceMatcher(faces)


def write(image, x, y, text, place):
    last_x, text_y, pitch = place
    for i, char in enumerate(reversed(text)):
        glyph = cv2.imread(str(ASSETS / sl.LEVEL_FONT / f"{NAMES.get(char, char)}.png"), cv2.IMREAD_GRAYSCALE)
        h, w = glyph.shape
        left, up = round(x + last_x - pitch * i) - w // 2, round(y + text_y) - h // 2
        area = image[up : up + h, left : left + w]
        area[glyph > 0] = glyph[glyph > 0][:, None]


def draw(tiles, *, top=286.0, pitch=sl.PITCH_X, width=1920, layout=sl.SPIRIT_LIST, dark=False):
    """`tiles`: rows of (number of the servant, level text, metal, and the skill levels if the layout has them).
    `dark`: they have nothing left to enhance. A set: only these, counted from the first tile."""
    size = round(1080 / layout.zoom), round(width / layout.zoom)
    image = np.full((*size, 3), (120, 90, 40), np.uint8)
    for r, row in enumerate(tiles):
        for c, (number, text, metal, *skills) in enumerate(row):
            x, y = round(size[1] / 2 + layout.left / layout.zoom + pitch * c), round(top + sl.PITCH_Y * r)
            is_dark = dark if isinstance(dark, bool) else r * layout.columns + c in dark
            face = cv2.resize(portrait(number), None, fx=sl.FACE_SCALE, fy=sl.FACE_SCALE, interpolation=cv2.INTER_CUBIC)
            fx, fy = round(x + sl.FACE_AT[0]), round(y + sl.FACE_AT[1])
            image[fy : fy + 176, fx : fx + 176] = face[:176, :176]
            image[y + 181 : y + 198, x + 4 : x + 180] = sl.COLORS.get(metal, (140, 40, 120))
            if metal in sl.PATTERNS:
                color, noise = sl.PATTERNS[metal]  # not one flat colour
                for start, sign in (0, 1), (1, -1):
                    image[y + 181 + start : y + 198 : 2, x + 4 : x + 180] = np.clip(
                        np.array(color) * (1 + sign * 0.6 * noise / max(color)), 0, 255)
            if is_dark:
                image[y : y + sl.TILE_H, x - 4 : x + 184] = image[y : y + sl.TILE_H, x - 4 : x + 184] * 0.41
                image[y + 72 : y + 120, x + 40 : x + 130] = (170, 170, 170)  # "Skill Lv.MAX", in two lines
            write(image, x, y, text, sl.LEVEL_PLACE)
            if skills and not is_dark:
                image[y + layout.covered[0] : y + layout.covered[1], x + 40 : x + 150] = (0, 200, 250)  # "can be enhanced"
            if skills:
                write(image, x, y, skills[0], sl.SKILL_PLACE)
    return image if layout.zoom == 1 else cv2.resize(image, (width, 1080), interpolation=cv2.INTER_CUBIC)


PAGE = [[(n, f"{n * 10}/90", "gold") for n in range(2, 10)], [(10, "100/120", "gold"), (11, "1/50", "gold")]]


@pytest.mark.parametrize("top", [257, 260.6, 262, 286, 300.5, 401])
def test_reads_servants_and_levels_at_any_scroll_position(matcher, top):
    tiles = sl.read_page(draw(PAGE, top=top), matcher)
    assert [(t.face.collection_no, t.level, t.max_level) for t in tiles] == [
        *((n, n * 10, 90) for n in range(2, 10)), (10, 100, 120), (11, 1, 50)]


@pytest.mark.parametrize("layout", [sl.SKILL_LIST, sl.APPEND_LIST])
def test_who_has_nothing_left_to_enhance(matcher, layout):
    """There is more text on their portraits, and it stays bright."""
    text = "/".join(["10"] * layout.skills)
    page = [[(n, "90/90", "gold", text) for n in range(2 + layout.columns * r, 2 + layout.columns * (r + 1)) if n < 13]
            for r in range(2)]
    tiles = sl.read_page(draw(page, layout=layout, top=230, dark=True), matcher, layout=layout)
    assert [t.face and t.face.collection_no for t in tiles[:layout.columns]] == list(range(2, 2 + layout.columns))


@pytest.mark.parametrize("layout", [sl.SKILL_LIST, sl.APPEND_LIST])
@pytest.mark.parametrize("dark", [set(range(99)), set(range(7)), set(range(99)) - {8}], ids=["all", "the first ones", "all but one"])
def test_dark_and_bright_cards_stand_in_one_list(layout, dark):
    """A strong account begins with dark ones, and once nothing was found."""
    text = "/".join(["10"] * layout.skills)
    page = [[(n % 12 + 1, "90/90", "gold", text) for n in range(layout.columns)] for _ in range(2)]
    tiles = sl.find_tiles(sl.tile_view(draw(page, layout=layout, top=230, dark=dark), layout), layout)
    assert len(tiles) == 2 * layout.columns
    assert [(t.metal, t.dark) for t in tiles] == [("gold", i in dark) for i in range(len(tiles))]


def test_cards_that_have_nothing_left_to_enhance_are_dark():
    """A real scan stopped at a row where three of five servants had all skills at 10."""
    page = [[(n, "90/90", "gold", "10/10/10") for n in range(2 + 5 * r, 7 + 5 * r)] for r in range(2)]
    image = draw(page, layout=sl.SKILL_LIST, top=230)
    left = round(960 + sl.SKILL_LIST.left)
    dark = slice(left - 4, left + round(2.95 * sl.PITCH_X * sl.SKILL_LIST.zoom))  # three columns
    image[:, dark] = (image[:, dark] * 0.41).astype(np.uint8)
    tiles = sl.find_tiles(sl.tile_view(image, sl.SKILL_LIST), sl.SKILL_LIST)
    assert {t.metal for t in tiles} == {"gold"} and len(tiles) >= 5


def test_skill_levels_in_the_list_to_enhance_skills(matcher):
    skills = ["1/1/3", "10/10/10", "1/-/-", "2/10/-", "7/8/9"]
    row = [(n, "80/90", "gold", text) for n, text in enumerate(skills, start=2)]
    image = draw([row], top=225, layout=sl.SKILL_LIST)
    tiles = sl.read_page(image, matcher, layout=sl.SKILL_LIST)
    assert [(t.face.collection_no, t.level, t.skill_levels) for t in tiles] == [
        (2, 80, (1, 1, 3)), (3, 80, (10, 10, 10)), (4, 80, (1, 0, 0)), (5, 80, (2, 10, 0)), (6, 80, (7, 8, 9))]
    assert "10/10/10" in sl.format_page(tiles) and "1/-/-" in sl.format_page(tiles)
    assert sl.read_page(image, matcher) == []  # five in a row are not the other list


def test_cards_that_cannot_be_chosen_are_found_in_every_row(matcher):
    """Members of the party, and other cards of the same servants, have a grey strip."""
    to_choose = sl.Layout(6, 1.3418, 141 - 960, (270, 1080), covered=(114, 140), party=True)
    members = {0, 1, 3, 4, 7}
    image = draw([[(6 * r + c + 1, "90/90", "gold") for c in range(6)] for r in range(2)], layout=to_choose, top=215)
    small = sl.tile_view(image, to_choose)
    for place in members:
        x, y = sl._column_x(small, place % 6, to_choose), round(215 + sl.PITCH_Y * (place // 6))
        small[y + 181 : y + 198, x + 4 : x + 180] = 60
    image = cv2.resize(small, (1920, 1080), interpolation=cv2.INTER_CUBIC)
    tiles = sl.read_page(image, matcher, layout=to_choose)
    assert [t.row * 6 + t.column for t in tiles] == list(range(12))
    assert {t.row * 6 + t.column for t in tiles if t.in_party} == members
    assert [t.face and t.face.collection_no for t in tiles] == list(range(1, 13))
    assert not any(t.in_party for t in sl.read_page(image, matcher, layout=replace(to_choose, party=False)))


def test_wide_screen(matcher):
    assert len(sl.read_page(draw(PAGE, width=2340), matcher)) == 10


def test_other_numbers_of_columns_are_refused(matcher):
    seven = [[(n, "80/80", "gold") for n in range(2, 9)]] * 3
    assert sl.read_page(draw(seven, pitch=240), matcher) == []
    assert sl.read_page(np.zeros((1080, 1920, 3), np.uint8), matcher) == []


def test_light_behind_a_card_does_not_hide_it(matcher):
    image = draw([PAGE[0]] * 3)
    x, y = round(960 + sl.SPIRIT_LIST.left + sl.PITCH_X * 4), round(286 + sl.PITCH_Y)
    image[y : y + 200, x - 20 : x + 2] = sl.METALS["gold"]  # as bright as the frame, beside one card
    assert len(sl.read_page(image, matcher)) == 24


def test_rows_that_are_cut_off_are_left_out(matcher):
    rows = [PAGE[0]] * 4
    assert {t.row for t in sl.read_page(draw(rows[:3], top=290), matcher)} == {0, 1, 2}
    cut = draw(rows[:3], top=290)
    cut[1000:] = 0
    assert len(sl.find_tiles(cut)) == 24
    assert len(sl.find_tiles(draw(rows[:3], top=450))) == 16  # the third one ends below the list


def draw_badge(image, column, name, top=286):
    sample = cv2.imread(str(ASSETS / "list_badges" / f"{name}.png"))
    x, y = round(960 + sl.SPIRIT_LIST.left + sl.PITCH_X * column) + sl.BADGE[1].start, top + sl.BADGE[0].start
    image[y : y + sample.shape[0], x : x + sample.shape[1]] = sample


def test_materials_are_not_servants(matcher, tmp_path):
    cards = []
    for number, name in ((50, "예지의 업화"), (51, "영령결정·별의 포우")):
        cv2.imwrite(str(tmp_path / f"{number}.png"), portrait(number))
        cards.append((Face(0, name, "saber", 5 if number == 50 else 3, ""), tmp_path / f"{number}.png"))
    row = [(50, "1/1", "gold"), (50, "1/1", "gold"), (51, "1/1", "silver"), (4, "1/1", "gold"), (4, "1/50", "gold")]
    image = draw([row])
    for column, name in enumerate(("rider", "ALL", "saber")):
        draw_badge(image, column, name)
    tiles = sl.read_page(image, matcher, sl.FaceMatcher(cards))
    assert [(t.material, t.class_name) for t in tiles] == [
        ("ember", "rider"), ("ember", "ALL"), ("fou", "saber"), ("np_up", ""), ("", "")]
    assert [t.face.collection_no for t in tiles[3:]] == [4, 4]
    assert "예지의 업화 ***** (rider)" in sl.format_page(tiles) and "S4 (saber) NP UP" in sl.format_page(tiles)


def test_unknown_or_contradicting_portraits_are_not_guessed(matcher):
    row = [(99, "80/80", "gold"), (2, "80/80", "silver"), *((n, "80/80", "gold") for n in range(3, 9))]
    unknown, wrong_metal, right, *_ = sl.read_page(draw([row]), matcher)
    assert unknown.face is None and wrong_metal.face is None
    assert wrong_metal.runner_up == "S2?" and right.face.collection_no == 3


def test_mash_may_have_any_metal(matcher):
    row = [(1, "70/80", "gold"), *((n, "80/80", "gold") for n in range(2, 9))]
    assert sl.read_page(draw([row]), matcher)[0].face.collection_no == 1


def test_grails_change_the_metal():
    """A real list had a servant of three stars at 100/100, and the scan stopped there."""
    def sure(rarity, level, metal):
        return sl.has_right_metal(rarity, sl.Tile(0, 0, 0, 0, metal, level, level))
    assert [m for m in sl.COLORS if sure(3, 70, m)] == ["silver", "grand"]
    assert [m for m in sl.COLORS if sure(3, 75, m)] == ["silver", "grand"]
    for rarity in range(1, 6):
        assert [m for m in sl.COLORS if sure(rarity, 100, m)] == ["gold", "grand"]
        assert sure(rarity, 120, "goldred") and not sure(rarity, 100, "goldred")
        assert sure(rarity, None, "gold") and sure(rarity, 90, "")
    assert sure(2, 65, "bronze") and not sure(2, 65, "gold") and sure(2, 75, "silver") and not sure(2, 70, "bronze")
    # In the order of the Noble Phantasms the cards show their level instead
    assert sure(3, 5, "gold") and sure(2, 1, "gold") and sure(3, 5, "silver") and not sure(5, 5, "silver")
    assert not sure(4, 80, "silver") and not sure(5, None, "silver") and not sure(0, 100, "gold")


def test_cards_with_any_frame_are_read(matcher):
    """Above level 100 and of a Grand Servant the strip is not flat. The list once began with such cards, and they were left out."""
    rows = [[(2, "120/120", "goldred"), (3, "100/100", "grand"), (4, "90/90", "?"), *((n, "90/90", "gold") for n in range(5, 10))],
            [(n, "90/90", "gold") for n in range(2, 8)] + [(8, "90/90", "?"), (9, "90/90", "grand")]]
    tiles = sl.read_page(draw(rows), matcher)
    assert [t.face.collection_no for t in tiles] == [*range(2, 10)] * 2
    assert [t.metal for t in tiles[:4]] == ["goldred", "grand", "", "gold"] and tiles[-1].metal == "grand"
    assert not any(t.in_party for t in tiles)


@pytest.mark.parametrize("known", [1, 2])
def test_a_first_row_of_other_frames(matcher, known):
    rows = [[(n, "100/100", "grand" if n % 2 else "?") for n in range(2, 10)]] + [[(n, "90/90", "gold") for n in range(2, 10)]] * known
    assert len(sl.read_page(draw(rows), matcher)) == 8 * (known + 1)


def test_one_strip_somewhere_is_not_a_list(matcher):
    """The screen of a servant had one, and was taken for the list."""
    image = draw([[(2, "90/90", "gold")]], top=286 + sl.PITCH_Y)
    assert sl.read_page(image, matcher) == []


def test_a_hidden_digit_is_not_read_as_another_number(matcher):
    image = draw([[(n, "90/90", "gold") for n in range(2, 10)]])
    image[286 + 10 : 286 + 24, 125 + 100 : 125 + 118] = 255
    assert sl.read_page(image, matcher)[0].level is None


INDEX = [{"id": 100100, "collectionNo": 2, "name": "A", "className": "saber", "rarity": 5, "type": "normal",
          "costume": {"100130": {"battleCharaId": 100130}}},
         {"id": 9935400, "collectionNo": 149, "name": "Boss", "className": "beast", "rarity": 5,
          "type": "enemyCollectionDetail", "costume": {}}]


CES = [{"collectionNo": 34, "name": "Kaleidoscope", "rarity": 5, "face": "https://example.test/Faces/f_94003400.png"}]
EMBER = [{"name": "Ember", "className": "saber", "rarity": 5, "face": "https://example.test/Faces/f_97015000.png"}]


def test_download_keeps_what_is_there_and_asks_once_for_what_is_absent(tmp_path, monkeypatch):
    asked = []

    def get(url):
        asked.append(url.rsplit("/", 1)[1])
        if url.endswith(".json"):
            return json.dumps(CES if "equip" in url else INDEX).encode()
        if "/svt/search" in url:
            return json.dumps(EMBER if url.endswith("combineMaterial") else []).encode()
        return None if "1001300" in url else face_cache.PNG_MAGIC + b"x"

    monkeypatch.setattr(face_cache, "_get", get)
    assert face_cache.update(tmp_path) == (6, 0, ["f_1001300.png"])
    assert len(asked) == 11 and len(face_cache.load_faces(tmp_path)) == 4  # the boss cannot be owned
    assert [f.name for f, _ in face_cache.load_faces(tmp_path, kind="materials")] == ["Ember"]
    asked.clear()
    assert face_cache.update(tmp_path) == (0, 6, ["f_1001300.png"]) and len(asked) == 4  # only the lists
    asked.clear()
    face_cache.update(tmp_path, retry=True)
    assert "f_1001300.png" in asked


def test_missing_cache_says_what_to_do(tmp_path):
    with pytest.raises(FileNotFoundError, match="harness.face_cache"):
        face_cache.load_faces(tmp_path)


@pytest.mark.parametrize("text,expected", [
    ("90/90", (90, 90)), ("1/1", (1, 1)), ("106/106", (106, 106)), ("101/120", (101, 120)), ("65/85", (65, 85)),
    ("90/96", (90, 96)), ("92/92", (92, 92)), ("86/86", None), ("97/97", None), ("100/105", (100, 105)), ("107/107", None), ("91/90", None), ("120/122", None),
])
def test_which_highest_levels_there_are(monkeypatch, text, expected):
    monkeypatch.setattr(sl, "_read_text", lambda *args: text)
    assert sl.read_level(np.zeros((9, 9), np.float32), sl.Tile(0, 0, 0, 0, "")) == expected


def test_text_is_read_although_the_place_is_a_pixel_off(matcher):
    image = draw(PAGE)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    for tile in sl.find_tiles(image):
        assert {sl.read_level(gray, replace(tile, y=tile.y + dy)) for dy in (-2, -1, 0, 1, 2)} == {sl.read_level(gray, tile)}
