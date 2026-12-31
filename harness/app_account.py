"""Turns the account that the app has exported (Settings, "계정 내보내기") into a roster for the programs on the PC.

    python -m harness.app_account laplace-account.json my_roster.json

It says the same as a scan of `account_scan`, so `orchestrator` and all that use it can read it. The
Mystic Codes stay out: `load_account` refuses a roster that has them.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .account_scan import SIMULATED_CES, _appends_entry, _put
from .face_cache import Face
from .item_list import Item, merge_resources
from .roster_scanner import VERSION, save_roster

CATALOG = Path(__file__).parents[1] / "android/app/src/main/assets/account/catalog.json"


def to_roster(account: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    """`account`: as `Account.toJson` of the app writes it, without what has its default value. Raises ValueError."""
    if not account.get("servants"):
        raise ValueError("서번트가 없는 파일입니다. 앱에서 계정을 먼저 읽고 내보내세요")
    servants = {n: Face(collection_no=n, name=name, class_name=kind, rarity=rarity, file=file)
                for n, name, kind, rarity, file in catalog["servants"]}
    essences = {n: (name, rarity) for n, name, rarity, *_ in catalog["ces"]}
    owned = account.get("craftEssences", [])
    if unknown := [s["number"] for s in account["servants"] if s["number"] not in servants] + [
            c["number"] for c in owned if c["number"] not in essences]:
        raise ValueError(f"{unknown} 번 카드를 모릅니다. 저장소의 게임 데이터가 앱보다 오래됐습니다")

    roster: dict[str, Any] = {"version": VERSION, "updated_at": "", "servants": [], "ces": [], "_unsupported_servants": []}
    for s in account["servants"]:
        locked = s.get("lockedSkills", [])
        # An app that was built without them. The simulator then takes them for locked, and nobody takes that for something that was read
        is_unread = "AppendSkills" in s.get("unread", [])
        known, shown = ({}, {}) if is_unread else _appends_entry(tuple(s.get("appends", [0] * 5)))
        growth = {"level": s.get("level", 1), "np_level": s.get("np", 1), "skill_levels": s.get("skills", [1] * 3)} | known
        _put(roster, servants[s["number"]], growth, shown | {
            "_locked_skills": locked, "_max_level": s.get("maxLevel", 1), "_cards": s.get("cards", 1)})

    roster["_ces"] = [{
        "collection_no": c["number"], "name": essences[c["number"]][0], "rarity": essences[c["number"]][1], "copies": c["copies"],
        "limit_breaks": c["limitBreaks"], "level": c["level"], "mlb_copies": c["fullCopies"],
    } for c in owned]
    for c in owned:
        part, full = SIMULATED_CES.get(c["number"], (None, None))
        roster["ces"] += [full] * c["fullCopies"] * bool(full) + [part] * (c["copies"] - c["fullCopies"]) * bool(part)

    materials = account.get("materials", {})
    roster["_materials"] = {"embers": materials.get("embers", {}), "fous": materials.get("fous", {}), "np_up": materials.get("npUp", {})}
    roster["_ce_exp"] = materials.get("ceExp", {})
    if account.get("qp") is not None:
        names = dict(catalog["items"])
        merge_resources(roster, account["qp"], [Item(i["key"], names.get(i["key"], ""), i["count"], None) for i in account.get("items", [])])
    if account.get("newest"):
        roster["_newest"] = account["newest"]
    return roster


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="앱에서 내보낸 계정을 PC의 roster.json 형식으로 바꿉니다")
    parser.add_argument("account", type=Path, help="앱에서 내보낸 파일")
    parser.add_argument("roster", type=Path, help="새로 만들 파일")
    parser.add_argument("--replace", action="store_true", help="파일이 이미 있으면 바꿉니다")
    args = parser.parse_args(argv)
    if args.roster.exists() and not args.replace:
        # It can be that of another account
        print(f"{args.roster}이(가) 이미 있습니다. 바꾸려면 --replace를 붙이세요", file=sys.stderr)
        return 1
    try:
        account = json.loads(args.account.read_text(encoding="utf-8-sig"))
        roster = to_roster(account, json.loads(CATALOG.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"바꾸지 못했습니다: {exc}", file=sys.stderr)
        return 1
    read = max(account.get("readAt", {}).values(), default=None)
    save_roster(args.roster, roster, updated_at=read and datetime.fromtimestamp(read).isoformat(timespec="seconds"))
    print(f"{args.roster}: 서번트 {len(roster['servants'])}기, 예장 {len(roster['_ces'])}종, 아이템 {len(roster.get('_items', []))}종")
    return 0


if __name__ == "__main__":
    sys.exit(main())
