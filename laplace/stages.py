"""The quests to train on, and which of them suit an account.

    python -m laplace.stages          # makes them once, into data/chaldeas_pool (a few minutes, not in git)

    pool = Pool.load()                # instead of chaldeas.load()
    stage = pool.sample(rng, account)
    battle = chaldeas.Battle(stage.key, team, mystic_code)

The engine keeps every quest that it gets as JSON for good, so millions of battles would fill the memory. Those of its game
data it reads only once. So the pool is a folder of game data: links to `chaldeas/data`, and our quests as more files there.

Three kinds, all with the enemies and the AI of real battles:

    story    the main story as it is
    scaled   the same with other HP and attack
    made     waves of different story battles, one after the other: three waves to farm, or one or two before a boss
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import zlib
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

import chaldeas as ce

from . import accounts

GAME = Path(ce.__file__).resolve().parent / "data"
FOLDER = Path(__file__).resolve().parents[1] / "data" / "chaldeas_pool"
VERSION = 1  # goes up when the pool has to be made again
KINDS = {"story": 0.6, "scaled": 0.2, "made": 0.2}  # how often each comes up
VARIANTS = 400  # of scaled and of made ones
FIRST_VARIANT = 990_000_000  # quest ids above those of the game
RANGE = 0.4, 1.1  # the main servants of an account have this share of the level that the game recommends
LEVELS = {"EX": 100}
WAVES, PLACES = 2, 6  # what `later` shows: how many waves ahead, enemies in each

# Lost battles that count as cleared, scenes without a battle, and those without a servant of one's own
LEFT_OUT = {"battleResultLoseQuestClear", "noBattle", "supportOnlyBattle", "supportOnlyForceBattle"}
NEEDS_SOMEBODY = {(3000913, 5), (3001007, 4), (3001303, 3), (3001315, 6)}  # lost at once without one servant of the story
HARMLESS = {"dataLostBattleUniqueSvt"}  # who may fight in the battles after this one
PARTY_SIZE = {"svtNum", "mySvtNum"}
# Of a quest only for the pages of Atlas Academy, or for what comes after the battle
UNUSED = {"drops", "scripts", "gifts", "presents", "messages", "hints", "phaseScripts", "phaseGifts", "availableEnemyHashes",
          "supportServants", "releaseConditions", "releaseOverwrites", "waveStartMovies", "bgm"}


@dataclass(frozen=True)
class Stage:
    key: tuple[int, int]  # for chaldeas.Battle
    kind: str
    level: int  # what the game recommends
    held_out: bool  # only for tests
    places: int  # servants in the party, with the friend
    own: int  # of them without the friend
    friend: bool
    boss: bool  # has an enemy with more than one HP bar
    hp: tuple[tuple[int, ...], ...]  # by wave, the HP of each enemy with all its bars
    bars: tuple[dict[str, list[int]], ...]  # by wave, the HP bars of an enemy by its place in the wave (deckId)
    enemies: tuple[tuple[int, int, int], ...]  # (class id, HP, enemies in its wave), for accounts.best_party


def is_held_out(quest_id: int) -> bool:
    """Every fifth quest of the main story is only for tests, the same ones as for the older models."""
    return zlib.crc32(str(quest_id).encode()) % 5 == 0


def level_of(quest: dict[str, Any]) -> int:
    text = str(quest.get("recommendLv") or 0)
    return next((n for name, n in LEVELS.items() if text.startswith(name)), None) or int((re.match(r"\d*", text) or [""])[0] or 0)


def party_size(quest: dict[str, Any]) -> tuple[int, int, bool] | None:
    """(servants in the party, own ones, whether a friend comes along). None if the quest wants certain servants."""
    rules = [r["restriction"] for r in quest.get("restrictions", ())]
    if any(r["type"] not in HARMLESS | PARTY_SIZE for r in rules):
        return None
    most = {"svtNum": accounts.PARTY, "mySvtNum": accounts.PARTY}
    for r in rules:
        if r["type"] in PARTY_SIZE:
            if r["rangeType"] not in ("equal", "below", "between"):
                return None
            most[r["type"]] = min(most[r["type"]], max(r["targetVals"]))
    friend = "noSupportList" not in quest["flags"] and most["svtNum"] > 1
    return most["svtNum"], min(most["mySvtNum"], most["svtNum"] - friend), friend


def _slim(quest: dict[str, Any]) -> dict[str, Any]:
    def clean(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in UNUSED}
        return [clean(v) for v in x] if isinstance(x, list) else x

    return clean(quest)


def _bars(stage: dict[str, Any]) -> dict[str, list[int]]:
    others = {e["npcId"]: e["hp"] for e in stage["enemies"] if e["deck"] == "shift"}
    return {str(e["deckId"]): [e["hp"], *(others[i] for i in e["enemyScript"].get("shift", ()) if i in others)]
            for e in stage["enemies"] if e["deck"] == "enemy"}


def describe(quest: dict[str, Any], kind: str, held_out: bool) -> Stage | None:
    size = party_size(quest)
    if size is None or size[1] < 1 or quest.get("isNpcOnly") or LEFT_OUT & set(quest["flags"]) or (quest["id"], quest["phase"]) in NEEDS_SOMEBODY:
        return None
    stages = [s for s in quest["stages"] if s.get("enemies")]
    if len(stages) != len(quest["stages"]):
        return None
    bars = [_bars(s) for s in stages]
    classes = [{str(e["deckId"]): e["svt"]["classId"] for e in s["enemies"] if e["deck"] == "enemy"} for s in stages]
    return Stage((quest["id"], quest["phase"]), kind, level_of(quest), held_out, *size, any(len(b) > 1 for wave in bars for b in wave.values()),
                 tuple(tuple(sum(b) for b in wave.values()) for wave in bars), tuple(bars),
                 tuple((classes[w][i], sum(b), len(wave)) for w, wave in enumerate(bars) for i, b in wave.items()))


# -- making it ----------------------------------------------------------------------------------------
def _scale(stage: dict[str, Any], hp: float, attack: float) -> None:
    for e in stage["enemies"]:
        e["hp"], e["atk"] = max(round(e["hp"] * hp), 1), max(round(e["atk"] * attack), 1)


def _is_plain(stage: dict[str, Any]) -> bool:
    """Whether a wave means the same in another quest"""
    return not (stage.get("fieldAis") or stage.get("turn") or stage.get("originalScript")
                or any(e["deck"] not in ("enemy", "shift") or "leader" in e["enemyScript"] for e in stage["enemies"]))


def scaled(rng: np.random.Generator, quest: dict[str, Any], id: int) -> dict[str, Any]:
    quest = copy.deepcopy(quest) | {"id": id, "phase": 1}
    hp, attack = np.exp(rng.uniform(np.log(0.6), np.log(1.7), 2))
    for stage in quest["stages"]:
        _scale(stage, hp, attack)
    return quest


def made(rng: np.random.Generator, quests: Sequence[dict[str, Any]], id: int) -> dict[str, Any]:
    """Waves of quests whose recommended levels are close, so that their enemies are about equally strong."""
    small: list[dict[str, Any]] = []
    while len(small) < 3:  # around some levels there are only special battles
        first = quests[int(rng.integers(len(quests)))]
        near = [q for q in quests if abs(level_of(q) - level_of(first)) <= 5]
        waves = [(s, any(e["deck"] == "shift" for e in s["enemies"])) for q in near for s in q["stages"] if _is_plain(s)]
        small, bosses = ([s for s, is_boss in waves if is_boss == wanted] for wanted in (False, True))
    is_boss = bool(bosses) and rng.random() < 0.5
    chosen = [small[int(i)] for i in rng.integers(len(small), size=int(rng.integers(1, 3)) if is_boss else 3)]
    if is_boss:
        chosen.append(bosses[int(rng.integers(len(bosses)))])
    stages = copy.deepcopy(chosen)
    for n, stage in enumerate(stages, 1):
        stage["wave"] = n
        _scale(stage, float(rng.uniform(0.8, 1.3)), float(rng.uniform(0.8, 1.2)))
    return copy.deepcopy({k: v for k, v in first.items() if k != "stages"}) | {
        "id": id, "phase": 1, "stages": stages, "flags": [], "restrictions": [], "isNpcOnly": False, "extraDetail": {}}


def _link_game_data(folder: Path) -> int:
    """@return the number of the first file of quests that is free"""
    import subprocess
    for file in GAME.iterdir():
        dst = folder / file.name
        try:
            os.symlink(file, dst)
        except OSError:
            if file.is_dir():
                subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(file)], check=True, stdout=subprocess.DEVNULL)
            else:
                try:
                    os.link(file, dst)
                except OSError:
                    shutil.copy2(file, dst)
    return 1 + len(list(GAME.glob("questPhases.*.json")))


def _start(quest: dict[str, Any], wave: int) -> np.ndarray:
    """The enemies as the observation of the engine shows them when this wave begins: (PLACES, UNIT)."""
    alone = {**quest, "stages": [{**quest["stages"][wave], "wave": 1}]}
    return ce.view(ce.Batch(ce.Battle(alone, [accounts.MASH], seed=0), 1, seed=0).obs)["enemies"][0].view(np.int32).reshape(PLACES, -1)[:, :ce.UNIT]


def build(folder: Path = FOLDER, seed: int = 0) -> None:
    ce.load(GAME)
    rng = np.random.default_rng(seed)
    story = {k: _slim(q) for k, q in ce.story_quests().items()}
    quests = [(q, d) for q in story.values() if (d := describe(q, "story", is_held_out(q["id"])))]
    known = [q for q, d in quests if not d.held_out]  # the variants must not tell anything about the tests
    for n in range(VARIANTS):
        for kind, q in (("scaled", scaled(rng, known[int(rng.integers(len(known)))], FIRST_VARIANT + 2 * n)),
                        ("made", made(rng, known, FIRST_VARIANT + 2 * n + 1))):
            quests.append((q, describe(q, kind, False)))
    waves = np.zeros((len(quests), max(len(q["stages"]) for q, _ in quests), PLACES, ce.UNIT), np.int32)
    for n, (q, _) in enumerate(quests):
        for w in range(1, len(q["stages"])):
            waves[n, w] = _start(q, w)

    new = folder.with_name(folder.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    number = _link_game_data(new)
    (new / f"questPhases.{number}.json").write_text(json.dumps([q for q, _ in quests], ensure_ascii=False), encoding="utf-8")
    np.savez_compressed(new / "waves.npz", waves=waves)
    (new / "stages.json").write_text(json.dumps({"version": VERSION, "unit": ce.UNIT, "stages": [asdict(d) for _, d in quests]}), encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)  # only links and what this has made
    new.rename(folder)


# -- using it -----------------------------------------------------------------------------------------
class Pool:
    def __init__(self, stages: Sequence[Stage], waves: np.ndarray) -> None:
        """waves: (stage, wave, PLACES, UNIT), the enemies when a wave begins. The first wave is empty: the observation has it."""
        self.stages, self.waves = list(stages), waves
        self.index = {s.key: n for n, s in enumerate(self.stages)}
        self.levels = np.array([s.level for s in self.stages])
        self.groups = {(kind, held_out): np.array([s.kind == kind and s.held_out == held_out for s in self.stages])
                       for kind in KINDS for held_out in (False, True)}

    @classmethod
    def load(cls, folder: Path = FOLDER) -> Pool:
        """Also loads the game data into the engine, which can be done only once in a process."""
        file = folder / "stages.json"
        about = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
        if (about.get("version"), about.get("unit")) != (VERSION, ce.UNIT):
            raise FileNotFoundError(f"{folder} is missing or old: run `python -m laplace.stages`")
        ce.load(folder)
        rows = [{k: tuple(map(tuple, v)) if k in ("hp", "enemies") else tuple(v) if k in ("key", "bars") else v for k, v in s.items()}
                for s in about["stages"]]
        return cls([Stage(**r) for r in rows], np.load(folder / "waves.npz")["waves"])

    @cached_property
    def book(self) -> ce.SkillBook:
        """What all skills and noble phantasms do"""
        return ce.SkillBook(GAME, GAME / "atlas")

    @cached_property
    def code_skills(self) -> dict[int, tuple[int, int]]:
        """Command code -> its skill, and the skill that this one sets off when the card is played (0 if there is none).

        About half of the codes only do something through the second one. shortcut: of two such skills, the first"""
        skills = self.book.of("skill")
        out = {}
        for id, code in accounts.command_codes().items():
            own = code["skills"][0]["id"]
            fired = [e["value"][0][0] for e in skills[own]["effects"] if e["buff"].startswith("commandcodeattack")]
            out[id] = own, fired[0] if fired else 0
        return out

    def later(self, stage: Stage, wave: int) -> np.ndarray:
        """The next waves after this one (from 1): (WAVES, PLACES, UNIT), zeros where there is none."""
        out = np.zeros((WAVES, *self.waves.shape[2:]), np.int32)
        ahead = self.waves[self.index[stage.key], wave:wave + WAVES]
        out[:len(ahead)] = ahead
        return out

    def sample(self, rng: np.random.Generator, account: accounts.Account, held_out: bool = False) -> Stage:
        """One that this account can try: neither far too hard nor far too easy. The tests are only real battles."""
        kind = "story" if held_out else str(rng.choice(list(KINDS), p=list(KINDS.values())))
        level = accounts.main_level(account)
        group = self.groups[kind, held_out]
        fits = np.flatnonzero(group & (self.levels >= level / RANGE[1]) & (self.levels <= level / RANGE[0]))
        if not len(fits):  # nothing is as easy as a new account needs it
            fits = np.flatnonzero(group & (self.levels == self.levels[group].min()))
        return self.stages[int(rng.choice(fits))]


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    build()
    made_pool = json.loads((FOLDER / "stages.json").read_text(encoding="utf-8"))["stages"]
    print({kind: sum(s["kind"] == kind for s in made_pool) for kind in KINDS}, sum(s["held_out"] for s in made_pool), "for tests")
