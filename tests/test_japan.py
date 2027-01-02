"""What the app gets for the Japanese server beside the Korean files."""
import json
import struct
from pathlib import Path

import pytest

from harness import japan, missions
from harness.face_cache import Face, ces_of, faces_of, with_more

ASSETS = Path(__file__).resolve().parent.parent / "android/app/src/main/assets"
OWN = ASSETS / japan.FOLDER


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def letters_of(path):
    data, at, found = path.read_bytes(), 7, set()
    count, height = struct.unpack(">HB", data[4:7])
    for _ in range(count):
        found.add(chr(struct.unpack(">H", data[at : at + 2])[0]))
        at += 15 + data[at + 14] * height
    assert at == len(data)
    return found


def test_only_who_korea_does_not_have():
    faces = [(Face(n, "", "", 5, file), Path(file)) for n, file in ((3, "c"), (1, "a"), (3, "c2"), (2, "b"))]
    assert {n: str(path) for n, (_, path) in japan.first_faces(faces, {1}).items()} == {2: "b", 3: "c"}


def test_bonds_by_any_flag():
    """Atlas Academy calls the first flag of 2533 unknown. Then the app counted one card more than the game."""
    row = {"collectionNo": 2533, "name": "約束の未来へ", "rarity": 4, "face": "https://x/f_93116700.png"}
    assert ces_of([row | {"flag": "unknown", "flags": ["svtEquipFriendShip"]}])[0].is_bond
    assert ces_of([row | {"flag": "svtEquipFriendShip"}])[0].is_bond
    assert not ces_of([row | {"flag": "normal", "flags": []}])[0].is_bond
    assert next(ce for ce in load(OWN / "account/catalog.json")["ces"] if ce[0] == 2533)[4] == 1


def test_portraits_of_two_people_on_one_card():
    """Only the long list names them"""
    rows = [{"id": n, "collectionNo": n, "name": "", "className": "caster", "type": "normal", "rarity": 5} for n in (466, 467)]
    url = "https://x/JP/Faces/f_{}.png"
    faces = {"ascension": {"1": url.format("4670")}, "costume": {"9": url.format("99")}, "transformGroup": {"1": url.format("4670_group")}}
    servants = [{"id": 466, "extraAssets": {"faces": {}}}, {"id": 467, "extraAssets": {"faces": faces}}]
    found = [face.file for face in faces_of(with_more(rows, servants))]
    assert len(found) == 9 and found[-1] == "f_4670_group.png"


def test_costs():
    def cost(qp, *items):
        return {"qp": qp, "items": [{"item": {"id": i}, "amount": n} for i, n in items]}

    servant = {"collectionNo": 470, "ascensionMaterials": {"0": cost(5, (6503, 2)), "1": cost(6, (6561, 3), (6564, 1))},
               "skillMaterials": {str(n): cost(n) for n in range(1, 11)}}
    # The last item has no picture, so nobody can know whether it is there
    found = japan.costs([servant])
    assert found["items"] == ["", "proof", "divine_lens"]
    assert found["servants"]["470"][0] == [[5, 1, 2], [6, 2, 3, 0, 1]]
    assert [step[0] for step in found["servants"]["470"][1]] == list(range(1, 11))


def test_names_of_quests():
    wars = [{"spots": [{"quests": [{"id": 5, "name": "燃える\u3000街"}, {"id": 6, "name": "other"}]}]}]
    assert japan.quest_names(wars, {5}) == {"5": "燃える 街"}


@pytest.mark.parametrize("kind", ["servants", "ces"])
def test_nothing_is_there_twice(kind):
    korean, new = ({row[0] for row in load(folder / "account/catalog.json")[kind]} for folder in (ASSETS, OWN))
    assert new and not korean & new


def test_every_card_has_a_portrait():
    names = load(OWN / "account/catalog.json")
    pictures = {p.stem for p in (OWN / "account/pictures").iterdir()}
    assert pictures == {row[-1] for row in names["servants"]} | {row[3] for row in names["ces"]}
    assert struct.unpack_from(">H", (OWN / "faces/ces.bin").read_bytes(), 4)[0] == len(names["ces"])
    assert {row[0] for row in names["servants"]} <= {int(n) for n in load(OWN / "account/costs.json")["servants"]}
    assert {key for key, _ in names["items"]} == {p.stem for p in (ASSETS / "Jp/items").iterdir()}


def test_there_is_a_picture_of_every_letter():
    names = load(OWN / "account/battle_names.json")
    assert {c for name in names for c in name} - {" "} == letters_of(OWN / "faces/name_letters.bin")
    quests = [*load(OWN / "quests/names.json").values(),
              *(n for war in load(OWN / "quests/free_quests.json") for p in war["places"] for n in (p["name"], *(q["name"] for q in p["quests"])))]
    assert {c for name in quests for c in name} - {" "} == letters_of(OWN / "quests/letters.bin")


def test_every_battle_has_a_japanese_name():
    assert {int(n) for n in load(OWN / "quests/names.json")} == japan.known_quests(ASSETS)


def test_missions_ask_for_what_the_quests_count():
    table = load(OWN / "quests/missions.json")
    counted = {int(i) for quest in table["daily"] for i in quest["traits"]}

    assert set(table["traits"]) == set(table["names"])
    assert {missions.ANYBODY, missions.SERVANT, missions.SERVANT_WITH + table["traits"]["人"]} <= counted
    assert {quest["level"] for quest in table["daily"]} == {5, 10, 25, 40, 60, 80}


def test_enemies_with_two_traits():
    def enemy(*traits):
        return {"deck": "enemy", "svt": {"className": "saber"}, "traits": [{"id": i} for i in traits]}

    battle = {"stages": [{"enemies": [enemy(1000, 202), enemy(202), enemy(1000)]}]}

    assert missions.enemies(battle, {0, 202, 1000, 1_000_202})[1] == {"0": 3, "202": 2, "1000": 2, "1000202": 1}
