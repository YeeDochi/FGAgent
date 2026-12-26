"""Plays a quest with the roster in the simulator and prints one JSON object: who should fight, or whom to raise first.

    python -m harness.mock_battle camelot_gawain --roster roster.json

The app runs this as a process of its own, because it keeps a processor core busy for a minute or more and has to be
possible to cancel. All of the thinking is in `orchestrator.plan_quest_attempt`.
"""
from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EFFORT = {"quick": {"budget": 8, "n_eval": 3, "max_candidates": 4}, "normal": {"n_eval": 5},
          "thorough": {"budget": 40, "n_eval": 10}}

CAMELOT, LB4, LB5, LB6 = "6특이점 카멜롯", "로스트벨트 4 유가 크셰트라", "로스트벨트 5 올림포스", "로스트벨트 6 아발론 르 페"
# Key -> boss, chapter, what to look out for, and what the simulator leaves out. `gimmicks` has the long English text.
KOREAN = {
    "camelot_gawain": ("태양의 기사 가웨인", CAMELOT, "필드가 '햇빛'이면 받는 피해 -30%, 공격력 +20%. 햇빛을 없애면 모두 풀립니다. "
                       "전체 버스터 보구가 스킬을 1턴 봉인하고, 근성이 있습니다.", ""),
    "camelot_lion_king": ("사자왕", CAMELOT, "긴 체력 게이지 하나. 전체 버스터 보구를 쓴 뒤 차지가 바로 1칸 차서 보구가 생각보다 빨리 옵니다.", ""),
    "babylonia_tiamat": ("티아마트", "7특이점 바빌로니아", "클래스 상성이 없습니다. 전체 아츠 보구가 다음 강화를 막고, 매혹이 통하지 않습니다.",
                         "생명의 바다, 네거 제네시스, 매 턴 4,000 피해"),
    "lb1_ivan": ("이반 뇌제", "로스트벨트 1 아나스타시아", "브레이크 2번. 첫 브레이크는 회복량을 절반으로, 두 번 모두 차지 +1. "
                 "전체 아츠 보구가 스킬 재사용을 1턴 늦추고, 아군 강화를 지웁니다.", "마술예장 대신 쓰는 골렘 스킬"),
    "lb2_skadi_valkyrie": ("스카사하=스카디와 오르트린데", "로스트벨트 2 괴터데메룽", "보스가 둘입니다. 스카디의 첫 브레이크는 아군 전체를 1턴 "
                           "스턴시키고, 두 번째는 적 전체의 차지를 채웁니다. 오르트린데는 강한 전체 퀵 보구를 씁니다.", "스카디가 차지를 채우고 시작하는 것"),
    "lb3_qsh": ("시황제", "로스트벨트 3 SIN", "브레이크마다 차지가 가득 찹니다. 첫 브레이크는 5턴 약화 무효, 두 번째는 아군 강화 해제. "
                "보구는 피해가 없지만 1턴 무적과 3턴 공격력 2배입니다. 스턴이 통하지 않습니다.", "초반 5턴 마스터 스킬 봉인, 매 턴 10,000 회복"),
    "lb4_arjuna_alter": ("신 아르주나와 공상수", LB4, "약화가 통하지 않고 받는 피해 -30%, 공격력 +50%. 첫 브레이크 뒤 5턴 동안 공격력 2배, "
                         "두 번째 뒤에는 무적을 뚫는 전체 버스터 보구를 바로 씁니다.", "공상수가 보구 피해를 절반만 받는 것, 시바와 비슈누의 가호"),
    "lb5_demeter": ("데메테르", LB5, "한 번에 50,000씩 회복하고 차지를 3칸 채우므로 오래 끌면 불리합니다. 첫 브레이크는 강화 해제와 다음 강화 3회 무효, "
                    "두 번째는 매 턴 10,000 회복과 근성. 약화가 통하지 않습니다.", "보구의 최대 HP 감소, 지원 포격"),
    "lb5_aphrodite": ("아프로디테", LB5, "3칸마다 전체 아츠 보구. 매혹과 혼란을 겁니다. 첫 브레이크는 스킬과 보구를 1턴 봉인하고, "
                      "두 번째는 방어를 낮추는 대신 공격력과 크리티컬이 오릅니다.", "보구의 추가 피해 상태, 칼리굴라와 황금 휴즈 베어의 지원"),
    "lb6_barghest": ("마견 바게스트", LB6, "아군의 최대 HP를 3,000씩 깎습니다. 불꽃은 강화 3개를 지우고 번개는 스턴을 겁니다. "
                     "첫 브레이크는 강화를 모두 지우고, 두 번째는 공격력을 계속 20% 낮춥니다.", "내 서번트를 2기까지만 데려가는 제한, NP 흡수"),
    "lb6_cernunnos": ("제신 케르눈노스", LB6, "브레이크 3번, 총 HP 130만. 저주를 쌓고 보구가 그 피해를 2배로 만듭니다. 받는 피해를 줄이는 "
                      "겹겹의 저주는 때릴 때마다 하나씩 벗겨집니다. 스턴과 매혹이 통하지 않습니다.", "겹겹의 저주가 10겹까지 쌓이는 것"),
    "lb6_oberon_vortigern": ("오베론 보티건", LB6, "전체 버스터 보구가 질서 속성에 1.5배 피해를 주고 1턴 재웁니다. 첫 브레이크 뒤에는 약화 상태인 "
                             "아군에게 더 큰 피해를 주고, 두 번째 뒤에는 차지가 차며 무적과 방어를 무시합니다.", "3턴 수면 스킬, 마슈와 알트리아 게스트 자리"),
}


def quests() -> list[dict[str, Any]]:
    """The quests that can be played, in story order."""
    from simulator.story_quests import list_story_quests

    out = []
    for q in list_story_quests():
        title, chapter, notes, left_out = KOREAN.get(q.key, (q.title, q.chapter, q.gimmicks_summary, ""))
        out.append({"key": q.key, "title": title, "chapter": chapter, "classes": list(q.recommended_classes),
                    "notes": notes, "left_out": left_out, "order_change": not q.disable_order_change})
    return out


@lru_cache(maxsize=1)
def story_battles() -> list[dict[str, Any]]:
    """Every battle of the main story by war, in story order. `restricted`: the quest limits who may come along, or has no
    support. `guest`: it brings a servant of the story. Neither is part of a mock battle."""
    from simulator import story_db

    wars = []
    for war_id in story_db.list_wars():
        war = story_db._read_war(*story_db._war_file(war_id, story_db.DEFAULT_DB_DIR))
        battles = [{
            "key": b["key"], "title": (b["kr_name"] or b["en_name"]) + (f" {b['phase']}/{b['total_phases']}" if (b["total_phases"] or 1) > 1 else ""),
            "level": b["recommend_lv"], "guest": b["has_guest_support"], "restricted": b["has_party_restriction"],
        } for b in story_db.list_battles(war_id=war_id)]
        wars.append({"id": war_id, "name": " ".join((war.get("name_kr") or war["name"]).split()), "battles": battles})
    return wars


def advice(roster: str, quest: str) -> dict[str, Any] | None:
    """What Trismegistus would do next. Unlike the mock battle it only asks the models, and nothing is done with it here.
    None if the battle or the account is unknown to them."""
    from .growth import next_step

    try:
        step = next_step(roster, quest)
    except ValueError:
        return None
    return {"action": step.action, "servant": step.servant, "level": step.level, "ascend": step.ascend, "gain": step.gain}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("quest")
    parser.add_argument("--roster", required=True)
    parser.add_argument("--effort", choices=EFFORT, default="normal")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        from trismegistus.orchestrator import plan_quest_attempt

        from .party_setup import cost_limit
        from .roster_scanner import load_roster

        # Known since a party was put into the game. A support takes the place of the last one there
        limit = load_roster(args.roster).get("_party_limit")
        cost = cost_limit(limit, without_last=True) if limit else None
        answer: dict[str, Any] = plan_quest_attempt(args.roster, args.quest, cost_limit=cost, **EFFORT[args.effort])
        answer["battles"] = EFFORT[args.effort]["n_eval"]  # behind every win rate
        answer["max_cost"] = limit
        answer["next_step"] = advice(args.roster, args.quest)
    except (OSError, ValueError, ImportError) as exc:
        answer = {"error": str(exc)}
    print(json.dumps(answer, ensure_ascii=False), flush=True)
    return 1 if "error" in answer else 0


if __name__ == "__main__":
    raise SystemExit(main())
