"""Record a battle frame by frame and write it as one self-contained HTML page."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .engine import BattleEngine


class RecordingEngine(BattleEngine):
    """BattleEngine that keeps a JSON-ready snapshot after every visible step in `frames`."""

    def __init__(self) -> None:
        super().__init__(enable_logging=True)  # frames are built from the log

    def reset(self, party, waves, seed=None, mystic_code=None, field_traits=()) -> None:
        self.frames: list[dict] = []
        self._picks: list[dict] = []
        self._result = None  # set while cards and enemies act
        super().reset(party, waves, seed, mystic_code, field_traits)
        self._snap([])

    def use_skill(self, servant_idx, skill_idx, ally_target_idx=None, np_choice=None, choice=None):
        log = super().use_skill(servant_idx, skill_idx, ally_target_idx, np_choice, choice)
        self._snap(log, actor=("party", servant_idx))
        return log

    def use_master_skill(self, skill_idx, ally_target_idx=None):
        log = super().use_master_skill(skill_idx, ally_target_idx)
        self._snap(log)
        return log

    def order_change(self, front_idx, back_idx):
        log = super().order_change(front_idx, back_idx)
        self._snap(log, actor=("party", front_idx))
        return log

    def _player_attacks(self, choices, result) -> None:
        self._result, self._seen = result, len(result.log)  # skills were already shown
        self._picks = [{"kind": c.kind, "index": c.index} for c in choices]
        self._snap([])
        super()._player_attacks(choices, result)
        if len(result.log) > self._seen:
            self._snap(self._new_lines(result))

    def _chain_bonus(self, chain, cards, result) -> None:
        super()._chain_bonus(chain, cards, result)
        if chain:
            self._snap(self._new_lines(result))

    def _apply_effects(self, effects, actor, allies, foes, ally, foe, log, *args, **kw) -> int:
        stars = super()._apply_effects(effects, actor, allies, foes, ally, foe, log, *args, **kw)
        if effects and self._result:  # an NP; plain skills are shown by use_skill
            side = "party" if allies is self.party else "enemies"
            self._snap(self._new_lines(self._result), actor=(side, next(i for i, u in enumerate(allies) if u is actor)))
        return stars

    def _attack(self, servant_idx, target_idx, card, pos, result, **kw) -> None:
        super()._attack(servant_idx, target_idx, card, pos, result, **kw)
        a = result.attacks[-1]
        note = "OVERKILL" if a.overkill_hits else ""
        self._snap(self._new_lines(result), actor=("party", servant_idx),
                   hit=("enemies", target_idx, a.damage, a.crit, note, a.special))

    def _enemy_hit(self, enemy, enemy_idx, servant_idx, is_np, card, crit, result) -> None:
        super()._enemy_hit(enemy, enemy_idx, servant_idx, is_np, card, crit, result)
        damage, _, special, note = re.search(r": ([\d,]+) dmg( CRIT)?( SPECIAL)?(?: \((\w+)\))?, HP", result.log[-1]).groups()
        self._snap(self._new_lines(result), actor=("enemies", enemy_idx),
                   hit=("party", servant_idx, int(damage.replace(",", "")), crit, note or "", bool(special)))

    def _process_breaks(self, log: list[str]) -> None:
        before = len(log)
        super()._process_breaks(log)
        if self._result and len(log) > before:
            self._snap(self._new_lines(self._result))

    def _end_turn(self, result) -> None:
        super()._end_turn(result)
        self._picks, self._result = [], None
        self._snap(self._new_lines(result))

    def _new_lines(self, result) -> list[str]:
        lines, self._seen = result.log[self._seen:], len(result.log)
        return lines

    def _snap(self, lines, actor=None, hit=None) -> None:
        def unit(u) -> dict:
            return {"name": u.name, "cls": u.class_name, "attribute": u.attribute, "hp": u.hp, "max_hp": u.effective_max_hp,
                    "buffs": [{"type": b.effect_type.value, "value": b.value, "turns": b.turns, "times": b.times,
                               "card": b.card and b.card.value, "versus": list(b.versus or b.grants)}
                              for b in u.buffs if not b.passive]}
        self.frames.append({
            "turn": self.turn, "wave": self.wave_idx + 1, "waves": len(self.waves), "state": self.state,
            "target": self.target_idx, "field": sorted(self.field_traits), "lines": list(lines),
            "party": [unit(s) | {"np": s.np, "np_level": s.np_level, "np_name": s.noble_phantasm.name, "np_card": s.noble_phantasm.card_type.value,
                                 "skills": [{"name": k.name, "cd": cd} for k, cd in zip(s.skills, s.cooldowns)]}
                      for s in self.party],
            "reserve": [unit(s) | {"np": s.np, "np_level": s.np_level} for s in self.reserve],
            "master": [{"name": s.name, "cd": cd} for s, cd in zip(
                self.mystic_code.skills if self.mystic_code else (), self.master_cooldowns)],
            "enemies": [unit(e) | {"charge": e.charge, "charge_max": e.charge_max,
                                   "break_bars": e.break_bars_remaining, "total_bars": e.total_bars} for e in self.enemies],
            "hand": [{"servant": c.servant_idx, "card": c.card_type.value, "stars": c.stars} for c in self.hand],
            "picks": self._picks,
            "actor": {"side": actor[0], "i": actor[1]} if actor else None,
            "hits": [dict(zip(("side", "i", "damage", "crit", "note", "special"), hit))] if hit else [],
        })


def write_html(frames: list[dict], path: str | Path) -> None:
    data = Path(__file__).with_name("data")
    template = (data / "replay_template.html").read_text(encoding="utf-8")
    names = json.loads((data / "ko.json").read_text(encoding="utf-8"))
    for key, value in (("__NAMES__", names), ("__FRAMES__", frames)):
        # Escaping "<" keeps "</script>" out of the page.
        template = template.replace(key, json.dumps(value, ensure_ascii=False).replace("<", "\\u003c"))
    Path(path).write_text(template, encoding="utf-8")
