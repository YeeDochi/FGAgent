"""What the Android app needs for Trismegistus v3 besides its own files, and samples to compare the app with the training.

    python scripts/export_v3_tables.py            # android/app/src/main/assets/ai/trismegistus_v3_tables.json
    python scripts/export_v3_tables.py --cases    # android/scripts/src/test/resources/ai/trismegistus_v3_cases.json

The numbers come from the same game data as those of `trismegistus.chaldeas_curriculum`. What the app has already is left out: the
costs, what quests drop, and the battles of the story (`decks/story.json`), of which only what differs in the training is here.

The table:

    battles      key -> what is not as in the app: "friend" (false: nobody comes along), "places" (servants in the party), "waves" (how
                 many enemies each has, as the app cuts long ones in two), "classes" (enemies whose class only shares its name)
    skip         battles that the net never saw, because they want certain servants or are no real battles
    noLevel      the level of those that are only marked "EX"
    classes      name of a class in the app -> its number
    relation     class of a servant -> class of an enemy -> what the damage is multiplied with, if that is not 1
    servants     collection number -> class, rarity, attack at Lv.1 and at the highest level without grails, then what the noble
                 phantasm hits: 0 nobody, 1 one, 2 all. That is one number, or five if it changes with the ascensions
    levels       rarity -> the highest level without grails
    caps         collection number -> the highest level after each ascension, if these are not ten levels apart
    exp          experience that each level needs in total, from level 1
    embers       experience that an ember gives, from one star
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

import numpy as np  # noqa: E402

from laplace import accounts, stages  # noqa: E402
from trismegistus import chaldeas_curriculum as curriculum  # noqa: E402

ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets"
TABLES = ASSETS / "ai" / "trismegistus_v3_tables.json"
MODEL = ASSETS / "ai" / "trismegistus_v3.onnx"
CASES = ROOT / "android" / "scripts" / "src" / "test" / "resources" / "ai" / "trismegistus_v3_cases.json"

ASCENSIONS = 4
NOBODY, ONE, ALL = 0, 1, 2
# Each star is worth three times the one before. The training only has embers of 4 stars. The bonus of the same class is left out
EMBERS = [curriculum.EMBER_EXP * 3 ** stars // 27 for stars in range(5)]
SEEDS = 40


def _story() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    story = json.loads((ASSETS / "decks" / "story.json").read_text(encoding="utf-8"))
    return {b["key"]: b for war in story["wars"] for b in war["battles"]}, story["enemies"]


def _battles() -> dict[str, Any]:
    known = {"/".join(map(str, s["key"])): s for s in json.loads((stages.FOLDER / "stages.json").read_text(encoding="utf-8"))["stages"]
             if s["kind"] == "story"}
    battles, enemies = _story()
    waves = {key: [[enemies[i] for i in wave] for wave in b["waves"]] for key, b in battles.items()}

    # The usual number of each name
    names: dict[str, dict[int, int]] = {}
    for key, s in known.items():
        for e, (class_id, _, _) in zip(sum(waves[key], []), s["enemies"], strict=True):
            count = names.setdefault(e["className"], {})
            count[class_id] = count.get(class_id, 0) + 1
    classes = {name: max(count, key=count.get) for name, count in sorted(names.items())}

    out = {}
    for key, s in known.items():
        mine = sum(waves[key], [])
        assert [e["hp"] + sum(e.get("bars", ())) for e in mine] == [hp for _, hp, _ in s["enemies"]], key
        assert any(e.get("bars") for e in mine) == s["boss"], key
        assert battles[key].get("level") in (None, s["level"]), key
        assert battles[key].get("level") or s["level"] == stages.LEVELS["EX"], key
        row: dict[str, Any] = {}
        if not s["friend"]:
            row["friend"] = False
        if s["places"] != accounts.PARTY:
            row["places"] = s["places"]
        if [len(w) for w in waves[key]] != [len(w) for w in s["hp"]]:
            row["waves"] = [len(w) for w in s["hp"]]
        others = {e["className"]: class_id for e, (class_id, _, _) in zip(mine, s["enemies"], strict=True)}
        assert all(others[e["className"]] == class_id for e, (class_id, _, _) in zip(mine, s["enemies"], strict=True)), key
        if others := {name: class_id for name, class_id in others.items() if class_id != classes[name]}:
            row["classes"] = others
        if row:
            out[key] = row
    return {"battles": out, "skip": [key for key in battles if key not in known], "noLevel": stages.LEVELS["EX"], "classes": classes}


def _hits(id: int) -> list[int]:
    """By ascension. The quests that upgrade a noble phantasm never change it."""
    flags = accounts._data()["np_flags"]

    def hits(limit: int, quests: int) -> int:
        found = flags.get(accounts.make_servant(id, 1, limit, [1] * 3, quests=(0, 0, 0, quests))["tdId"], ())
        return ALL if "attackEnemyAll" in found else ONE if "attackEnemyOne" in found else NOBODY

    out = [hits(limit, 0) for limit in range(ASCENSIONS + 1)]
    assert all(hits(limit, 9) == out[limit] for limit in range(ASCENSIONS + 1)), id
    return out[:1] if len(set(out)) == 1 else out


def tables() -> dict[str, Any]:
    data, battles = accounts._data(), _battles()
    servants = sorted(data["servants"].values(), key=lambda s: s["collectionNo"])
    levels = {s["rarity"]: s["lvMax"] for s in servants}
    assert all(levels[s["rarity"]] == s["lvMax"] for s in servants)
    caps = {s["collectionNo"]: [s["ascensionAdd"]["lvMax"]["ascension"][str(i)] for i in range(ASCENSIONS + 1)] for s in servants}
    exp = {tuple(curriculum._exp_table()[s["growthCurve"]][:max(levels.values())]) for s in servants}
    assert len(exp) == 1  # they only differ in how the attack grows
    seen = {*battles["classes"].values(), *(i for b in battles["battles"].values() for i in b.get("classes", {}).values())}
    return battles | {
        "relation": {a: {b: x for b, x in sorted(data["relation"].get(a, {}).items()) if b in seen and x != 1}
                     for a in sorted({s["classId"] for s in servants})},
        "servants": {s["collectionNo"]: [s["classId"], s["rarity"], s["atkBase"], s["atkMax"], *_hits(s["id"])] for s in servants},
        "levels": [levels[r] for r in range(len(levels))],
        "caps": {s["collectionNo"]: c for s in servants
                 if (c := caps[s["collectionNo"]]) != [s["lvMax"] - 10 * (ASCENSIONS - i) for i in range(ASCENSIONS + 1)]},
        "exp": list(exp.pop()),
        "embers": EMBERS,
    }


# -- samples ------------------------------------------------------------------------------------------
def _key(stage: stages.Stage) -> str:
    return "/".join(map(str, stage.key))


def _step(venv: Any, action: int) -> list[Any]:
    """What the app has to answer"""
    from trismegistus.train_v3_curriculum import COLLECT, EMBER

    env = venv.env
    number = lambda i: env._svt_info(env.account.servants[i])["collectionNo"]  # noqa: E731
    kind, arg = venv._action_to_env(action)
    if kind == "Farm":
        return [kind, "Embers" if action == EMBER else "Qp"]
    if kind == "Collect":
        assert action >= COLLECT
        source, times = env.best_source(arg)
        # After a defeat it is a daily quest, and those are asked for by their class
        return [kind, source.id, times] if env.ahead_mode else ["Farm", "Training", source.level, source.id.split()[0]]
    if kind == "RaiseSkill":
        return [kind, number(arg[0]), arg[1] + 1]
    return [kind] if arg is None else [kind, number(arg)]


def _case(venv: Any, names: list[str], action: int, step: list[Any]) -> dict[str, Any]:
    """After a battle was won, the app gets that one, and the next one is the first of those to come."""
    env = venv.env
    acc, at = env.account, env.start + env.stage_idx
    is_won = not env.ahead_mode and not env.defeats
    coming = [_key(s) for s in env.upcoming]
    done = env.wars[:env.wars.index(env.war_of[env.current_stage.key])]
    return {
        "name": f"stage {env.curriculum_stage}, {'won' if is_won else 'ahead' if env.ahead_mode else f'{env.defeats} defeats'}",
        "servants": [[env._svt_info(s)["collectionNo"], s["lv"], env._asc_cap(s), s["tdLv"], s["atkFou"], *s["skillLvs"],
                      *(k + 1 for k in range(3) if s["skillIds"][k] is None)] for s in acc.servants],
        "limit": acc.cost_limit, "qp": env.inv.qp, "embers": env.inv.embers,
        "items": [env.inv.materials.get(k, 0) for k in names],
        "battle": _key(env.story[max(at - 1, 0)] if is_won else env.current_stage),
        "upcoming": [_key(env.current_stage), *coming] if is_won else coming,
        "isWon": is_won, "mayRaise": not env.must_fight, "wars": list(done) if env.ahead_mode else None,
        "losses": env.losses, "defeats": env.defeats,
        "obs": [round(float(x), 6) for x in venv.obs], "mask": np.flatnonzero(venv.mask).tolist(),
        "action": action, "step": step,
        # The best quest for each one, whatever the net says
        "sources": [(s[0].id, s[1]) if (s := env.best_source(i)) else None for i in venv.slots],
    }


def _can_ask(venv: Any, in_app: set[int]) -> bool:
    """Whether the app can have the same question"""
    env = venv.env
    # Stage 0 never farms, but the player can always do that after a defeat
    if env.curriculum_stage == 0 and env.defeats:
        return False
    # `ahead` is over with the first try
    if env.ahead_mode and env.defeats:
        return False
    # The app counts these steps by itself. Only after a win the question says that they are over
    if env.must_fight and (env.ahead_mode or env.defeats):
        return False
    # The app does not know the experience since the last level, and can't ascend those whom `decks.json` has not
    return not any(env.exp[i] or env._svt_info(env.account.servants[i])["collectionNo"] not in in_app for i in venv.slots)


def cases() -> dict[str, Any]:
    import onnxruntime as ort

    from trismegistus.train_v3_curriculum import VectorizedCurriculumEnv

    net = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    names = sorted({k for a, s in curriculum._load_costs().values() for _, items in a + s for k in items} - {""})
    in_app = {s["number"] for s in json.loads((ASSETS / "decks" / "decks.json").read_text(encoding="utf-8"))["servants"]}
    pool, rng = stages.Pool.load(), np.random.default_rng(0)
    found: dict[tuple[Any, ...], dict[str, Any]] = {}
    for stage in (0, 1, 2):
        venv = VectorizedCurriculumEnv(pool, curriculum_stage=stage)
        for seed in range(SEEDS):
            venv.reset(seed=seed)
            done = False
            while not done:
                env = venv.env
                logits = net.run(None, {"obs": venv.obs[None], "action_mask": venv.mask[None]})[0][0]
                action = int(logits.argmax())
                if _can_ask(venv, in_app):
                    step = _step(venv, action)
                    # One of each kind
                    kind = (stage, env.ahead_mode, bool(env.defeats), env.must_fight, bool(venv.mask[0]), step[0],
                            step[1] if step[0] == "Farm" else step[0] == "Collect" and step[1].isdigit())
                    if kind not in found:
                        found[kind] = _case(venv, names, action, step)
                # Not only what the net would do, for more kinds of states. Some fight until they may not any more
                if seed % 4 == 0 and venv.mask[0]:
                    action = 0
                elif rng.random() < 0.3:
                    action = int(rng.choice(np.flatnonzero(venv.mask)))
                *_, done, _ = venv.step(action)
    return {"items": names, "cases": list(found.values())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", action="store_true", help="the samples for the test of the app instead of the table")
    out, content = (CASES, cases()) if parser.parse_args().cases else (TABLES, tables())
    if out == CASES:
        text = json.dumps(content["items"]) + ',\n"cases": [\n' + ",\n".join(json.dumps(c, separators=(",", ":")) for c in content["cases"])
        text = f'{{"items": {text}\n]}}\n'
    else:
        text = "{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in content.items()) + "\n}\n"
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"{out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
