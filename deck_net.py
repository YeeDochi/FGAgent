"""Neural deck builder: rates (party, craft essences, quest) without playing a single battle.

deck_builder.py plays every deck it considers. Here a small network looks at hundreds of them at once and only the best few
are played, by the same battle model and with the same score (deck_builder.battle_score).

    python deck_net.py train --samples 150 --epochs 25 --save models/deck_net.pt
    python deck_net.py recommend --quest camelot_gawain --model models/deck_net.pt --pool-size 18

The network never sees who a servant is, only what the servant does (`DeckEncoder`), so it can rate servants it was not
trained on. It learns what *our* battle model wins with, and has to be trained again when that model changes much.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as nnf

import deck_builder as db
from advisor import PolicyRunner, resolve_default_model
from env.fgo_sim_env import (
    ATLAS_DEFAULT_PATH, ATLAS_NA_PATH, ATLAS_NA_TRAIN_SPLIT, ATLAS_TRAIN_SPLIT, ENEMY_ATTRS, ENEMY_CLASSES,
    TRAINING_FIELD_TRAITS,
)
from simulator import (
    CRAFT_ESSENCES, CardType, CraftEssence, Effect, EffectType as E, Enemy, Servant, TargetType as T, load_quest,
)
from simulator import formulas as F
from simulator.models import append2_np, append5_uses
from simulator.quests import load_quest_rules
from simulator.servant_pool import _PRESETS, FIELD_TRAITS, parse_servant
from simulator import story_db
from simulator.story_quests import sample_story_quest

ROOT = Path(__file__).parent
DEFAULT_NET = "models/deck_net.pt"
DECK_SIZE, FRONT_SIZE = db.DECK_SIZE, db.FRONT_SIZE
MAX_SCORE = db.WIN_POINTS + db.SPEED_POINTS + db.PERFECT_POINTS + db.SURVIVOR_POINTS  # of deck_builder.battle_score

# Friends offered by `recommend` unless told otherwise: what most friend lists have, ready to use their NP
FRIEND_SUPPORTS: tuple[dict[str, Any], ...] = tuple(
    {"name": name, "ce": "kaleidoscope_mlb", "append2": 10} for name in db.META_SUPPORTS)


# --- Features ---------------------------------------------------------------------------------------------------

# What effects are added up as
_KINDS = ("buster", "arts", "quick", "atk", "np_dmg", "charge", "regen", "cooldown", "evade", "invuln", "guts", "heal",
          "def_up", "taunt", "def_down", "control", "stars", "crit", "np_gain", "drain")
_K = {kind: i for i, kind in enumerate(_KINDS)}
_EFFECT_KIND: dict[E, tuple[str, float]] = {  # effect -> (kind, factor that brings its value to roughly 0..1)
    E.BUSTER_UP: ("buster", 1), E.ARTS_UP: ("arts", 1), E.QUICK_UP: ("quick", 1), E.ATK_UP: ("atk", 1),
    E.NP_DMG_UP: ("np_dmg", 1), E.POWER_UP: ("np_dmg", 1),
    E.NP_CHARGE: ("charge", 1 / 100), E.NP_REGEN: ("regen", 1 / 100), E.COOLDOWN_DOWN: ("cooldown", 1 / 3),
    E.EVADE: ("evade", 1), E.INVULN: ("invuln", 1), E.SPECIAL_INVULN: ("invuln", 1), E.GUTS: ("guts", 1),
    E.GUTS_RATE: ("guts", 1), E.HEAL: ("heal", 1 / 5000), E.HP_REGEN: ("heal", 1 / 5000), E.DEF_UP: ("def_up", 1),
    E.DAMAGE_CUT: ("def_up", 1 / 2000), E.TAUNT: ("taunt", 1), E.DEF_DOWN: ("def_down", 1), E.STUN: ("control", 1),
    E.CHARM: ("control", 1), E.SKILL_SEAL: ("control", 1), E.NP_SEAL: ("control", 1), E.CHARGE_DOWN: ("control", 1),
    E.STAR_GAIN: ("stars", 1 / 50), E.STAR_REGEN: ("stars", 1 / 50), E.CRIT_DMG_UP: ("crit", 1),
    E.NP_GAIN_UP: ("np_gain", 1), E.HP_DRAIN: ("drain", 1 / 5000), E.HP_LOSS: ("drain", 1 / 5000),
}
_ON_OFF = {"evade", "invuln", "guts", "taunt", "control"}  # count as 1, their value means something else
_EVERY_TURN = {E.NP_REGEN, E.HP_REGEN, E.STAR_REGEN, E.HP_DRAIN}
_LONG = 5  # turns that a buff without a limit is taken to last, and between two NPs of a servant
_FIGHT = 10  # turns of a long battle, in which something that works once counts for a tenth
_HURTS_FOES = {"def_down", "control"}
_FOES = {T.ONE_ENEMY, T.ALL_ENEMIES}
_OWN = {T.SELF, T.ONE_ALLY, T.ALL_ALLIES}  # targets that can be the user
_GIVEN = {T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES, T.NOT_ONE_ALLY, *_FOES}  # ... and that help the others
_NP_EFFECT_WORTH = 0.5  # of an effect that comes with an NP, next to one of a skill that is ready on turn 1
_UNSURE = 0.5  # share of an effect for allies with some trait: who gets it depends on the deck

_COLORS = (CardType.BUSTER, CardType.ARTS, CardType.QUICK)
_COLOR_KINDS = [_K["buster"], _K["arts"], _K["quick"]]
_COUNTER = 1.5  # class advantage from which a servant counts as an answer to an enemy
_STAT = 15_000  # ATK and HP of a strong servant


def _log_hp(hp: float) -> float:
    return math.log10(max(hp, 1.0)) / 6


class DeckEncoder:
    """Feature vectors of decks for one quest.

    What a servant or a CE is worth in this quest is worked out once, and decks are put together from that by array
    operations, so hundreds of decks take about as long as one. FEATURE_NAMES tells what each number is.
    """

    def __init__(self, waves: Sequence[Sequence[Enemy]], field_traits: Collection[str] = ()) -> None:
        if not waves or not all(waves):
            raise ValueError("every quest needs at least one wave, and every wave at least one enemy")
        if isinstance(field_traits, str):
            raise ValueError("field_traits must be a list of trait names, not one string")
        self.field = frozenset(field_traits)
        self.enemies = [e for wave in waves for e in wave]
        hp = np.array([e.max_hp + sum(e.break_bars) for e in self.enemies], dtype=float)
        self.hp_share = hp / hp.sum()
        self.bar_hp = hp / [e.total_bars for e in self.enemies]  # damage does not carry over to the next bar
        self.defence = np.array([self._defence(e) for e in self.enemies])
        self.wave_starts = np.cumsum([0, *(len(w) for w in waves[:-1])])
        self.wave_hp = np.add.reduceat(hp, self.wave_starts)
        self.boss = int(hp.argmax())
        # Damage the party takes per turn at neutral class advantage: three actions, and the NPs as their turn comes
        self.incoming = F.ATTACK_RATE * float(np.mean([
            min(sum(e.max_actions for e in wave), 3) * np.mean([e.atk for e in wave])
            + sum(e.atk * e.np_mult * (FRONT_SIZE if e.np_aoe else 1) / (e.charge_max + 1) for e in wave if e.charge_max)
            for wave in waves]))
        self.quest = self._quest_features(waves, hp)
        # Row 0 is an empty slot. The objects are kept because the rows are found by id.
        nobody = np.zeros((6, len(_KINDS))), np.zeros(len(self.enemies)), np.zeros(len(self.enemies))
        self._servants: dict[int, tuple[Any, int]] = {id(None): (None, 0)}
        self._servant_rows: list[tuple] = [(self._servant_stats(None), *nobody)]
        self._ces: dict[int, tuple[Any, int]] = {id(None): (None, 0)}
        self._ce_rows: list[tuple] = [((0.0, 0.0, 0.0), nobody[0][:2])]

    # What the quest is

    def _defence(self, e: Enemy) -> float:
        always = [p for p in e.passives if p.target in (T.SELF, T.ALL_ALLIES) and self._field_fits(p)]
        return sum(b.value for b in (*always, *e.buffs) if b.effect_type is E.DEF_UP and not b.versus)

    def _quest_features(self, waves: Sequence[Sequence[Enemy]], hp: np.ndarray) -> dict[str, float]:
        enemies, share = self.enemies, self.hp_share
        out = {
            "waves": len(waves) / 3, "total_hp": _log_hp(hp.sum()), "boss_hp": _log_hp(hp.max()),
            "break_bars": sum(len(e.break_bars) for e in enemies) / 3,
        }
        for c in F.CLASS_ATK_MOD:
            out[f"class_{c}"] = float(sum(s for s, e in zip(share, enemies) if e.class_name == c))
        for w in range(3):  # a 4th wave and later ones share the numbers of the 3rd
            found = range(w, len(waves)) if w == 2 else range(w, min(w + 1, len(waves)))
            out[f"wave{w + 1}_enemies"] = float(np.mean([len(waves[i]) for i in found])) / 3 if found else 0.0
            out[f"wave{w + 1}_hp"] = _log_hp(np.mean([self.wave_hp[i] for i in found])) if found else 0.0
        out["crowd_hp"] = float(sum(self.wave_hp[w] for w, wave in enumerate(waves) if len(wave) > 1) / hp.sum())
        out |= {f"field_{t}": float(t in self.field) for t in sorted(FIELD_TRAITS)}
        out |= {
            "enemy_atk": float(share @ [e.atk for e in enemies]) / _STAT,
            "enemy_defence": float(share @ self.defence),
            "enemy_np": float(share @ [e.np_mult * (3 if e.np_aoe else 1) / e.charge_max if e.charge_max else 0 for e in enemies]) / 5,
            "enemy_actions": float(share @ [e.max_actions for e in enemies]) / 3,
            "enemy_crit": float(share @ [e.crit_rate for e in enemies]),
        }
        return out

    # What effects are worth here

    def _field_fits(self, e: Effect) -> bool:
        return all(not wanted or not self.field.isdisjoint(wanted) for wanted in (e.needs_field, e.while_field))

    def _share(self, traits: tuple[str, ...], need_all: bool = False) -> float:
        """HP share of the enemies with these traits."""
        return float(sum(s for s, e in zip(self.hp_share, self.enemies) if e.matches(traits, need_all)))

    def _chance(self, e: Effect, owner: Servant | None) -> float:
        """How much of an effect counts on average."""
        if not self._field_fits(e):
            return 0.0
        chance = min(e.probability, 1.0) * e.use_rate * (e.roll[1] - e.roll[0] if e.roll else 1.0)
        if e.versus:
            chance *= self._share(e.versus, e.versus_all)
        if e.needs:
            if e.target in _FOES:
                chance *= self._share(e.needs)
            elif e.target is T.SELF and owner is not None:
                chance *= owner.matches(e.needs)
            else:
                chance *= _UNSURE
        return chance

    def _add_up(self, effects: Sequence[Effect], owner: Servant | None = None, cooldown: int = _FIGHT) -> np.ndarray:
        """(6, kinds): what the effects do for their user, for the others, and altogether; first when they are used and
        then on average in every turn, if they are used again after each `cooldown`."""
        out = np.zeros((6, len(_KINDS)))
        option = min((e.choice for e in effects if e.choice is not None), default=None)
        for e in effects:
            kind, factor = _EFFECT_KIND.get(e.effect_type, ("", 0))
            # Of several options the engine takes the first. DEF_DOWN and the like on oneself are a price, not a help.
            if not kind or e.choice != option and e.choice is not None or (e.target in _FOES) != (kind in _HURTS_FOES):
                continue
            value = (1.0 if kind in _ON_OFF else e.value * factor) * self._chance(e, owner)
            at_once = value * ((e.turns if 0 < e.turns < _LONG else _LONG) if e.effect_type in _EVERY_TURN else 1)
            per_turn = value * (1 if e.turns < 0 else min(max(e.turns, 1) / max(cooldown, 1), 1))
            reach = np.array([e.target in _OWN, e.target in _GIVEN, 1])
            out[:, _K[kind]] += *(at_once * reach), *(per_turn * reach)
        return out

    # Servants and CEs

    def _servant_stats(self, s: Servant | None) -> tuple[float, ...]:
        if s is None:
            return (0.0,) * 21
        np_, foes = s.noble_phantasm, self.enemies
        attack = np.array([F.class_advantage(s.class_name, e.class_name) for e in foes])
        risk = np.array([F.class_advantage(e.class_name, s.class_name) for e in foes])
        deals = np_.damage_mult > 0
        cards = np.mean([[F.card_damage(1.0, c, 2, atk_class=s.class_name, def_class=e.class_name, atk_attr=s.attribute,
                                        def_attr=e.attribute) for c in s.deck] for e in foes], axis=1)
        refund = np.mean([F.np_gain_per_hit(s.card_np_gain.get(c, s.np_gain), c, 2) * len(s.hits[c]) for c in s.deck])
        return (
            1.0, float(self.hp_share @ attack), float(attack[self.boss]), float(self.hp_share @ risk), s.atk, s.max_hp,
            *(float(np_.card_type is c) for c in _COLORS), float(deals and np_.is_aoe), float(deals and not np_.is_aoe),
            float(not deals), np_.damage_mult / 10, append2_np(s.append2_level), append5_uses(s.append5_level) / 3,
            float(self.hp_share @ cards), float(refund) / 100, *(s.deck.count(c) / len(s.deck) for c in _COLORS),
            float(np.mean([skill.cooldown for skill in s.skills])) / 10 if s.skills else 1.0,
        )

    def _servant_row(self, s: Servant) -> tuple:
        np_ = s.noble_phantasm
        works = sum((self._add_up(skill.effects, s, skill.cooldown) for skill in s.skills), self._add_up(s.passives, s))
        with_np = self._add_up((*np_.pre_effects, *np_.effects), s, _LONG) * _NP_EFFECT_WORTH
        with_np[:3, _K["regen"]] += with_np[:3, _K["charge"]]  # "charge" is only what helps to use the first NP
        with_np[:3, _K["charge"]] = 0
        special = [s.matches(np_.special_traits, np_.special_all) if np_.special_own
                   else e.matches(np_.special_traits, np_.special_all) for e in self.enemies]
        damage = np.array([F.np_damage(  # per point of ATK, without buffs
            1.0, np_.card_type, np_.damage_mult, atk_class=s.class_name, def_class=e.class_name, atk_attr=s.attribute,
            def_attr=e.attribute, special_mult=np_.special_mult if hit else 1.0) for e, hit in zip(self.enemies, special)])
        counters = np.array([F.class_advantage(s.class_name, e.class_name) >= _COUNTER for e in self.enemies], dtype=float)
        return self._servant_stats(s), works + with_np, damage, counters * (np_.damage_mult > 0)

    def _ce_row(self, ce: CraftEssence) -> tuple:
        return (ce.starting_np, ce.atk, ce.hp), self._add_up(ce.effects)[[0, 3]]

    def _index(self, item: Any, known: dict[int, tuple[Any, int]], rows: list[tuple], build: Any) -> int:
        if id(item) not in known:
            known[id(item)] = item, len(rows)
            rows.append(build(item))
        return known[id(item)][1]

    def encode(self, decks: Sequence[tuple[Sequence[Servant], Sequence[CraftEssence | str | None]]]) -> np.ndarray:
        """(decks, INPUT_DIM) of (party, CEs) pairs in formation order; None as a CE leaves what the servant wears."""
        who, wears = np.zeros((2, len(decks), DECK_SIZE), dtype=int)
        for d, (party, ces) in enumerate(decks):
            if not 1 <= len(party) <= DECK_SIZE or len(ces) != len(party):
                raise ValueError(f"a deck needs 1 to {DECK_SIZE} servants and one CE (or None) for each")
            for i, (s, ce) in enumerate(zip(party, ces)):
                if isinstance(ce, str):
                    if ce not in CRAFT_ESSENCES:
                        raise ValueError(f"unknown craft essence {ce!r}, choose from {', '.join(CRAFT_ESSENCES)}")
                    ce = CRAFT_ESSENCES[ce]
                who[d, i] = self._index(s, self._servants, self._servant_rows, self._servant_row)
                wears[d, i] = self._index(s.ce if ce is None else ce, self._ces, self._ce_rows, self._ce_row)
        slots, team = self._deck_features(who, wears)
        quest = np.broadcast_to(np.array([*self.quest.values()]), (len(decks), len(self.quest)))
        slots = np.stack([*slots.values()], axis=2).reshape(len(decks), -1)
        return np.concatenate([quest, slots, np.stack([*team.values()], axis=1)], axis=1).astype(np.float32)

    def _deck_features(self, who: np.ndarray, wears: np.ndarray) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
        """({name: (decks, slots)}, {name: (decks,)}) for tables of servant and CE rows."""
        stats, sums, damage, counters = (np.array(column) for column in zip(*self._servant_rows))
        ce_stats, ce_sums = (np.array(column) for column in zip(*self._ce_rows))
        (present, advantage, boss_advantage, risk, atk, hp, buster, arts, quick, aoe, single, support, np_mult, append2, append5,
         cards, refund, buster_cards, arts_cards, quick_cards, cooldowns) = np.moveaxis(stats[who], 2, 0)
        color, deck_color = np.stack([buster, arts, quick], axis=2), np.stack([buster_cards, arts_cards, quick_cards], axis=2)
        # (decks, slots, kinds) each; the last three per turn
        own, given, total, own_rate, given_rate, _ = np.moveaxis(sums[who], 2, 0)
        ce_np, ce_atk, ce_hp = np.moveaxis(ce_stats[wears], 2, 0)
        ce, ce_rate = np.moveaxis(ce_sums[wears], 2, 0)
        front = slice(FRONT_SIZE)
        deals = aoe + single
        atk, hp = atk + ce_atk * present, hp + ce_hp * present

        def from_others(gifts: np.ndarray) -> np.ndarray:
            """What everybody gets from the front line, not counting the servant's own share."""
            out = np.repeat(gifts[:, front].sum(1, keepdims=True), DECK_SIZE, axis=1)
            out[:, front] -= gifts[:, front]
            return out

        alone, helped = own + ce, from_others(given)

        def wave_shares(buffs: np.ndarray) -> np.ndarray:
            """(decks, slots, waves): share of the wave's HP that one NP takes away."""
            power = (atk * (1 + (color * buffs[..., _COLOR_KINDS]).sum(2)) * (1 + buffs[..., _K["np_dmg"]]))[..., None]
            hits = power * damage[who] * np.maximum(1 + buffs[..., [_K["atk"]]] - self.defence, 0)
            hits = np.minimum(hits, self.bar_hp)
            return np.where(aoe[..., None] > 0, np.add.reduceat(hits, self.wave_starts, axis=2),
                            np.maximum.reduceat(hits, self.wave_starts, axis=2)) / self.wave_hp

        solo, supported = wave_shares(alone), wave_shares(alone + helped)
        start = (ce_np + append2) / 100
        ready = np.minimum(start + own[..., _K["charge"]], 1.0)
        ready_with_help = np.minimum(start + own[..., _K["charge"]] + helped[..., _K["charge"]], 1.0)
        ce_color = (color * ce[..., _COLOR_KINDS]).sum(2)
        # A battle in the long run: each of the front line plays one of the three cards of a turn
        steady = own_rate + ce_rate + from_others(given_rate)
        card_damage = atk * cards * (1 + steady[..., _K["atk"]]) * (1 + (deck_color * steady[..., _COLOR_KINDS]).sum(2))
        np_rate = refund * (1 + steady[..., _K["np_gain"]]) + steady[..., _K["charge"]] + steady[..., _K["regen"]]
        pace = card_damage / self.wave_hp.mean() + np_rate * supported.mean(2)  # share of a wave per turn
        bulk = hp / np.maximum(risk, 0.5)  # HP at neutral class advantage
        dodging = np.minimum(steady[..., _K["evade"]] + steady[..., _K["invuln"]], 1.0)
        slots = {
            "present": present, "class_advantage": advantage / 2, "boss_advantage": boss_advantage / 2, "class_risk": risk / 2,
            "atk": atk / _STAT, "hp": hp / _STAT,
            "np_buster": buster, "np_arts": arts, "np_quick": quick,
            "np_aoe": aoe, "np_single": single, "np_support": support, "np_mult": np_mult,
            "self_charge": own[..., _K["charge"]], "party_charge": given[..., _K["charge"]],
            **{f"{kind}_up" if kind in _KINDS[:5] else kind: total[..., _K[kind]] for kind in _KINDS if kind != "charge"},
            "append5": append5, "start_np": start, "ce_atk": ce_atk / 2000, "ce_hp": ce_hp / 2000,
            "ce_atk_up": ce[..., _K["atk"]], "ce_np_dmg": ce[..., _K["np_dmg"]], "ce_color": ce_color,
            "ce_regen": ce[..., _K["regen"]], "ce_stars": ce[..., _K["stars"]], "ce_drain": ce[..., _K["drain"]],
            "np_ready": ready, "np_ready_with_help": ready_with_help,
            "np_share": solo.mean(2), "np_share_with_help": supported.mean(2), "np_share_last_wave": supported[..., -1],
            "card_damage": card_damage / 5000, "np_rate": np_rate, "pace": np.minimum(pace, 1.0), "bulk": bulk / _STAT,
            "deck_buster": buster_cards, "deck_arts": arts_cards, "cooldowns": cooldowns,
            "steady_atk": steady[..., _K["atk"]], "steady_np_dmg": steady[..., _K["np_dmg"]], "steady_dodging": dodging,
            "steady_heal": steady[..., _K["heal"]],
        }

        colors_met = (color * deals[..., None] * helped[..., _COLOR_KINDS])[:, front].sum(1)
        cleared = np.minimum((supported * ready_with_help[..., None])[:, front].sum(1), 1.5)
        gifts = given[:, front].sum(1)
        turns = len(self.wave_hp) / np.clip(pace[:, front].sum(1), 0.01, 1.0)
        # Turns that the party's HP last, with a fifth of the damage always getting through
        loss = (1 - dodging[:, front].mean(1)) * (1 - np.clip(steady[:, front, _K["def_up"]].mean(1), 0, 0.8))
        healing = 5000 * steady[:, front, _K["heal"]].sum(1) / max(self.incoming, 1.0)
        endurance = np.maximum(bulk.sum(1) / max(self.incoming, 1.0) / np.maximum(loss - healing, 0.2), 0.1)
        team = {
            "battery": gifts[:, _K["charge"]], "battery_reserve": given[:, FRONT_SIZE:, _K["charge"]].sum(1),
            "start_np": start[:, front].sum(1),
            "dealers_ready": (deals * (ready >= 1))[:, front].sum(1) / 3,
            "dealers_ready_with_help": (deals * (ready_with_help >= 1))[:, front].sum(1) / 3,
            "buster_synergy": colors_met[:, 0], "arts_synergy": colors_met[:, 1], "quick_synergy": colors_met[:, 2],
            "color_synergy": colors_met.sum(1),
            "aoe_dealers": aoe[:, front].sum(1) / 3, "single_dealers": single[:, front].sum(1) / 3,
            "supports": support[:, front].sum(1) / 3,
            "aoe_dealers_reserve": aoe[:, FRONT_SIZE:].sum(1) / 3, "single_dealers_reserve": single[:, FRONT_SIZE:].sum(1) / 3,
            "supports_reserve": support[:, FRONT_SIZE:].sum(1) / 3,
            "class_coverage": counters[who[:, front]].max(1) @ self.hp_share,
            "class_coverage_all": counters[who].max(1) @ self.hp_share,
            "class_advantage": (advantage * deals)[:, front].max(1) / 2,
            **{f"given_{kind}": gifts[:, _K[kind]] for kind in ("atk", "np_dmg", "cooldown", "heal", "def_up", "def_down", "control", "stars")},
            "dodges": total[:, front][..., [_K["evade"], _K["invuln"], _K["guts"]]].sum((1, 2)) / 3,
            "wave_cleared": cleared.mean(1), "first_wave_cleared": cleared[:, 0], "last_wave_cleared": cleared[:, -1],
            "hardest_wave_cleared": cleared.min(1),
            "front_hp": hp[:, front].sum(1) / _STAT / 3, "all_hp": hp.sum(1) / _STAT / 6, "all_atk": atk.sum(1) / _STAT / 6,
            "front_risk": risk[:, front].mean(1) / 2, "damage_taken": loss, "healing": np.minimum(healing, 1.0),
            "front_damage": card_damage[:, front].sum(1) / 15_000, "all_damage": card_damage.sum(1) / 30_000,
            "front_bulk": bulk[:, front].sum(1) / _STAT / 3, "all_bulk": bulk.sum(1) / _STAT / 6,
            "turns_needed": np.log10(turns), "endurance": np.log10(endurance), "margin": np.log10(endurance / turns),
        }
        return slots, team


def _feature_names() -> tuple[tuple[str, ...], int, int]:
    """(names, features of the quest, features of a slot), read off the encoder itself so that they cannot differ."""
    encoder = DeckEncoder([[Enemy(name="", class_name="saber", max_hp=1, atk=1)]])
    slots, team = encoder._deck_features(*np.zeros((2, 1, DECK_SIZE), dtype=int))
    return ((*(f"quest.{n}" for n in encoder.quest), *(f"slot{i}.{n}" for i in range(DECK_SIZE) for n in slots),
             *(f"team.{n}" for n in team)), len(encoder.quest), len(slots))


FEATURE_NAMES, QUEST_DIM, SLOT_DIM = _feature_names()
INPUT_DIM = len(FEATURE_NAMES)


def encode_deck_quest(
    party: Sequence[Servant], ces: Sequence[CraftEssence | str | None], quest_waves: Sequence[Sequence[Enemy]],
    field_traits: Collection[str] = (),
) -> np.ndarray:
    """Feature vector of one deck, shape (INPUT_DIM,). Use one DeckEncoder for many decks of the same quest."""
    return DeckEncoder(quest_waves, field_traits).encode([(party, ces)])[0]


# --- Network ----------------------------------------------------------------------------------------------------

class DeckSynergyNet(nn.Module):
    """Deck features -> (chance to win, deck strength), both 0..1. Strength x MAX_SCORE is the expected battle_score,
    which adds up wins, speed and survivors, and for lost battles the share of enemy HP removed.

    Inputs are brought to one scale inside the network, so an exported model takes the plain features.
    """

    def __init__(self, input_dim: int = INPUT_DIM, hidden: tuple[int, int] = (192, 128), dropout: float = 0.4) -> None:
        super().__init__()
        self.register_buffer("mean", torch.zeros(input_dim))
        self.register_buffer("scale", torch.ones(input_dim))
        self.layers = nn.Sequential(
            nn.Linear(input_dim, hidden[0]), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(hidden[0], hidden[1]), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(hidden[1], 2),
        )

    def fit_scale(self, x: torch.Tensor) -> None:
        """Take the input scale from training data. Features that never change there are switched off: nothing can be
        learned about them, and their random weights would only add noise once they do change."""
        std = x.std(0, correction=0)
        self.mean.copy_(x.mean(0))
        self.scale.copy_(torch.where(std > 1e-4, 1 / std.clamp(min=1e-4), 0.0))

    def logits(self, x: torch.Tensor) -> torch.Tensor:
        return self.layers(((x - self.mean) * self.scale).clamp(-5, 5))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(self.logits(x))

    @property
    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def predict(self, features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(win probabilities, expected battle scores) of a batch of feature vectors."""
        self.eval()
        with torch.inference_mode():
            win, strength = self(torch.from_numpy(np.atleast_2d(features))).numpy().T
        return win, strength * MAX_SCORE


def save_deck_net(net: DeckSynergyNet, path: str | Path, metrics: dict[str, Any] | None = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": net.state_dict(), "feature_names": list(FEATURE_NAMES), "metrics": metrics or {}}, path)


def load_deck_net(path: str | Path) -> DeckSynergyNet:
    if not Path(path).exists():
        raise FileNotFoundError(f"no deck model at {path}; train one with: python deck_net.py train --save {path}")
    saved = torch.load(path, map_location="cpu", weights_only=True)
    if tuple(saved["feature_names"]) != FEATURE_NAMES:
        raise ValueError(f"{path} was trained with other deck features; train it again")
    net = DeckSynergyNet()
    net.load_state_dict(saved["state_dict"])
    return net.eval()


def export_deck_net_onnx(net: DeckSynergyNet, path: str | Path, opset: int = 17) -> None:
    """ONNX model "features" (batch, INPUT_DIM) -> "win_and_strength" (batch, 2)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        net.eval(), (torch.zeros(1, INPUT_DIM),), str(path), opset_version=opset, input_names=["features"],
        output_names=["win_and_strength"], dynamic_axes={"features": {0: "batch"}, "win_and_strength": {0: "batch"}},
        dynamo=False,  # like export_onnx.py: one self-contained file
    )


# --- Decks to rate ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Proposal:
    deck: db.DeckCandidate
    friend_slot: int | None  # where the friend's servant stands; None = all six are the player's own

    @property
    def pair(self) -> tuple[list[Servant], list[str | None]]:
        return self.deck.party, self.deck.ce_keys


def _as_roster(servants: Sequence[Servant | db.RosterEntry]) -> list[db.RosterEntry]:
    """Plain servants get a key that copies of one servant share. The NP is part of it because names are not unique."""
    return [s if isinstance(s, db.RosterEntry) else db.RosterEntry(s, f"{s.name} ({s.class_name}, {s.noble_phantasm.name})")
            for s in servants]


def propose_decks(
    roster: Sequence[db.RosterEntry], ce_pool: Sequence[str], waves: Sequence[Sequence[Enemy]], n: int,
    rng: np.random.Generator, friends: Sequence[tuple[Servant, str | None]] = (),
) -> list[Proposal]:
    """Up to `n` different decks: deck_builder's rules of thumb first, then variations of them and random decks.

    With `friends`, (servant, CE) pairs, every deck has one of them in front, who may be a copy of an own servant.
    """
    db._check_inputs(roster, ce_pool)
    dps = np.array([db._dps_score(r.servant, waves) for r in roster])
    support = np.array([db._support_score(r.servant) for r in roster])
    weights = 0.2 + dps / max(dps.max(), 1e-9) + support / max(support.max(), 1e-9)
    seeds = db._seed_genomes(roster, ce_pool, dps, support)
    out: dict[tuple, Proposal] = {}
    for attempt in range(20 * n):  # a tiny roster runs out of new decks
        if len(out) >= n:
            break
        if attempt < len(seeds):
            genome = seeds[attempt]
        elif rng.random() < 0.3:
            order = rng.permutation(len(roster))
            members = list({roster[i].key: int(i) for i in order}.values())[:DECK_SIZE]
            ces = [ce_pool[i] for i in rng.permutation(len(ce_pool))[:DECK_SIZE]]
            genome = tuple(members), (*ces, *[None] * (DECK_SIZE - len(ces)))
        else:
            genome = seeds[int(rng.integers(len(seeds)))]
            for _ in range(int(rng.integers(1, 6))):
                genome = db._mutate(genome, roster, ce_pool, weights, rng)
        deck, slot, friend = db._to_candidate(genome, roster), None, None
        if friends:
            slot, friend = int(rng.integers(FRONT_SIZE)), int(rng.integers(len(friends)))
            deck.party[slot], deck.ce_keys[slot] = friends[friend]
            deck.keys[slot] = f"friend:{friends[friend][0].name}"
        out.setdefault((tuple(deck.keys), tuple(deck.ce_keys), slot, friend), Proposal(deck, slot))
    return list(out.values())


# --- Training data ----------------------------------------------------------------------------------------------

_POOLS = {
    "atlas_train": (ATLAS_DEFAULT_PATH, slice(ATLAS_TRAIN_SPLIT)),
    "atlas_unseen": (ATLAS_DEFAULT_PATH, slice(ATLAS_TRAIN_SPLIT, None)),
    "atlas_all": (ATLAS_DEFAULT_PATH, slice(None)),
    "atlas_na_train": (ATLAS_NA_PATH, slice(ATLAS_NA_TRAIN_SPLIT)),
    "atlas_na_unseen": (ATLAS_NA_PATH, slice(ATLAS_NA_TRAIN_SPLIT, None)),
    "atlas_na_all": (ATLAS_NA_PATH, slice(None)),
}


@lru_cache(maxsize=None)
def _pool_records(pool_mode: str) -> tuple[dict[str, Any], ...]:
    """Atlas records of the servants in env.fgo_sim_env.get_servant_pool, which only has them fully grown."""
    if pool_mode == "preset":
        return tuple(_PRESETS.values())
    if pool_mode not in _POOLS:
        raise ValueError(f"unknown pool_mode {pool_mode!r}, choose from preset, {', '.join(_POOLS)}")
    path, part = _POOLS[pool_mode]
    records = json.loads((ROOT / path).read_text(encoding="utf-8"))
    return tuple([d for d in records if d["className"] in F.CLASS_ATK_MOD and d["noblePhantasms"]][part])


def sample_box(n: int, pool_mode: str, rng: np.random.Generator, *, early: bool = False) -> list[db.RosterEntry]:
    """`n` different servants (fewer if the pool is small): full, mid, or early-account (Lv.1-50) growth."""
    records = list({d["collectionNo"]: d for d in _pool_records(pool_mode) if d["collectionNo"] > 0}.values())
    box = []
    for i in rng.choice(len(records), size=min(n, len(records)), replace=False):
        r = rng.random()
        if early:
            # New / early-story account: mostly Lv.1-55 with occasional Lv.70-90 carry
            lv_scale = float(rng.uniform(0.75, 1.0)) if r < 0.2 else float(rng.uniform(0.15, 0.6))
            growth = dict(
                np_level=int(rng.choice([1, 2, 3, 5], p=[0.6, 0.2, 0.1, 0.1])),
                skill_levels=[int(lv) for lv in rng.integers(1, 7, size=3)],
                fou_atk=int(rng.integers(0, 31)) * 10,
                fou_hp=int(rng.integers(0, 31)) * 10,
                level_scale=lv_scale,
            )
        elif r < 0.45:
            growth = dict(np_level=int(rng.choice([1, 2, 3, 5], p=[0.5, 0.2, 0.1, 0.2])), fou_atk=1000, fou_hp=1000,
                          append2_level=int(rng.choice([0, 10])), append5_level=int(rng.integers(0, 11)))
        elif r < 0.8:
            growth = dict(np_level=int(rng.integers(1, 6)), skill_levels=[int(lv) for lv in rng.integers(1, 11, size=3)],
                          fou_atk=int(rng.integers(0, 101)) * 10, fou_hp=int(rng.integers(0, 101)) * 10,
                          level_scale=float(rng.uniform(0.55, 1.0)))
        else:
            growth = dict(np_level=int(rng.integers(1, 4)), skill_levels=[int(lv) for lv in rng.integers(1, 7, size=3)],
                          fou_atk=int(rng.integers(0, 41)) * 10, fou_hp=int(rng.integers(0, 41)) * 10,
                          level_scale=float(rng.uniform(0.15, 0.6)))
        box.append(db.RosterEntry(parse_servant(records[i], **growth), str(records[i]["collectionNo"])))
    return box


@lru_cache(maxsize=1)
def _main_story_battles() -> tuple[dict[str, Any], ...]:
    try:
        return tuple(story_db.list_battles())
    except Exception:
        return ()


def sample_quest(rng: np.random.Generator, *, early: bool = False) -> tuple[str, list[list[Enemy]], dict[str, Any]]:
    """(kind, waves, rules for evaluate_deck) of a random "farming", "boss", "story", or "main_story" quest.

    Most are hard: the battle model wins easy ones with any deck, which teaches nothing about decks."""
    main_story = _main_story_battles()
    if early and main_story:
        early_pool = [b for b in main_story if b["war_id"] <= 106] or list(main_story)
        b = early_pool[int(rng.integers(len(early_pool)))]
        waves = story_db.load_quest(b["key"])
        rules = {"field_traits": story_db.load_quest_field(b["key"])}
        return "story", waves, rules

    kind = str(rng.choice(["farming", "boss", "story"], p=[0.25, 0.35, 0.40]))
    if kind == "story":
        if main_story and rng.random() < 0.5:
            b = main_story[int(rng.integers(len(main_story)))]
            return kind, story_db.load_quest(b["key"]), {"field_traits": story_db.load_quest_field(b["key"])}
        spec = sample_story_quest(rng)
        return kind, spec.build_waves(), {"field_traits": spec.field_traits, "disable_order_change": spec.disable_order_change}

    # One or two classes per quest, as in the game; bosses are often of an extra class
    extra = [c for c in F.CLASS_ATK_MOD if c not in ENEMY_CLASSES]
    classes = [str(rng.choice(extra if rng.random() < (0.3 if kind == "boss" else 0.1) else ENEMY_CLASSES)) for _ in range(2)]

    def enemy(hp: float, atk: float, class_name: str, **kwargs: Any) -> Enemy:
        return Enemy(name=class_name, class_name=class_name, attribute=str(rng.choice(ENEMY_ATTRS)), max_hp=int(hp), atk=int(atk), **kwargs)

    waves = []
    if kind == "farming":
        level = rng.uniform(0.7, 2.2)  # from daily quests to the hardest event quests
        for wave_hp in np.array([60_000, 90_000, 170_000]) * level:
            shares = rng.dirichlet(np.full(int(rng.choice([1, 2, 3], p=[0.2, 0.25, 0.55])), 4.0))
            waves.append([enemy(wave_hp * s, rng.uniform(5500, 10_500), classes[i % 2], np_aoe=bool(s > 0.6))
                          for i, s in enumerate(shares)])
    else:
        for _ in range(int(rng.integers(0, 3))):
            waves.append([enemy(rng.uniform(25_000, 60_000), rng.uniform(6500, 9500), classes[i % 2])
                          for i in range(int(rng.integers(1, 4)))])
        hp = math.exp(rng.uniform(math.log(200_000), math.log(1_600_000)))
        bars = rng.dirichlet(np.full(int(rng.integers(1, 5)), 8.0)) * hp
        boss = enemy(bars[0], rng.uniform(9000, 16_000), classes[0], np_aoe=bool(rng.random() < 0.7), max_actions=int(rng.integers(1, 4)),
                     charge_max=int(rng.integers(3, 6)), break_bars=tuple(int(b) for b in bars[1:]), crit_rate=0.1)
        waves.append([boss, *(enemy(rng.uniform(25_000, 80_000), rng.uniform(6500, 9500), classes[1])
                              for _ in range(int(rng.integers(0, 3))))])
    field = rng.choice(TRAINING_FIELD_TRAITS, size=int(rng.integers(1, 3)), replace=False) if rng.random() < 0.3 else ()
    return kind, waves, {"field_traits": tuple(str(f) for f in field)}


def default_policy() -> str:
    """The newest exported battle model, models/fgo_sim_ppo_v<number>_best.onnx."""
    found = {int(m[1]): p for p in (ROOT / "models").glob("fgo_sim_ppo_v*_best.onnx")
             if (m := re.fullmatch(r"fgo_sim_ppo_v(\d+)_best", p.stem))}
    return str(found[max(found)]) if found else resolve_default_model(None)


def collect_deck_dataset(
    n_samples: int, pool_mode: str = "atlas_na_train", policy_path: str | Path | None = None, seed: int = 0, *,
    out_path: str | Path | None = None, n_eval: int = 2, decks_per_quest: int = 6, early_prob: float = 0.0,
    verbose: bool = False,
) -> Path:
    """Play `n_samples` decks and save what they were and how they did. Returns the path of the .npz file.

    Every `decks_per_quest` decks share a quest, a random box of 12 to 24 servants with some CEs, and the seeds of their
    `n_eval` battles, because a deck only has to beat the others that one player could take to one quest. "group" tells
    which decks belong together. "avg_turns" is NaN for decks that never won.
    """
    if min(n_samples, n_eval, decks_per_quest) < 1:
        raise ValueError("n_samples, n_eval and decks_per_quest must be at least 1")
    policy_path = policy_path or default_policy()
    runner = PolicyRunner(policy_path)
    rng = np.random.default_rng(seed)
    friends = [db._support_member(spec, "friend") for spec in FRIEND_SUPPORTS]
    features, results, groups, kinds = [], [], [], []
    group, started = 0, time.perf_counter()
    while len(results) < n_samples:
        early = bool(early_prob > 0.0 and rng.random() < early_prob)
        kind, waves, rules = sample_quest(rng, early=early)
        box_size = int(rng.integers(6, 15)) if early else int(rng.integers(12, 25))
        box = sample_box(box_size, pool_mode, rng, early=early)
        ce_count = int(rng.integers(2, 8)) if early else int(rng.integers(6, 19))
        ce_pool = [str(ce) for ce in rng.choice(list(CRAFT_ESSENCES), size=ce_count)]
        guests = [(s, str(rng.choice(list(CRAFT_ESSENCES)))) for s, _ in friends] if rng.random() < 0.5 else []
        pool = propose_decks(box, ce_pool, waves, 5 * decks_per_quest, rng, guests)
        size = min(decks_per_quest, n_samples - len(results), len(pool))
        chosen = [pool[i] for i in rng.choice(len(pool), size=size, replace=False)]
        features.append(DeckEncoder(waves, rules["field_traits"]).encode([p.pair for p in chosen]))
        battle_seed = int(rng.integers(2**31))
        for p in chosen:
            results.append(db.evaluate_deck(p.deck, waves, runner, n_eval, battle_seed, **rules))
        groups += [group] * size
        kinds += [kind] * size
        group += 1
        if verbose and (group % 25 == 0 or len(results) >= n_samples):
            print(f"[데이터] {len(results)}/{n_samples}덱, 퀘스트 {group}개, {time.perf_counter() - started:.0f}초", flush=True)

    out = Path(out_path or ROOT / "data" / f"deck_dataset_{n_samples}_s{seed}.npz")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out, features=np.concatenate(features), group=np.array(groups), kind=np.array(kinds),
        win_rate=np.array([r.win_rate for r in results], dtype=np.float32),
        avg_turns=np.array([r.avg_turns if r.win_rate else np.nan for r in results], dtype=np.float32),
        score=np.array([r.score for r in results], dtype=np.float32),
        progress=np.array([r.avg_progress for r in results], dtype=np.float32),
        feature_names=np.array(FEATURE_NAMES), n_eval=n_eval, policy=Path(policy_path).name, pool_mode=pool_mode,
    )
    return out if out.suffix == ".npz" else out.with_name(out.name + ".npz")  # savez adds it


# --- Training ---------------------------------------------------------------------------------------------------

def _ranks(values: np.ndarray) -> np.ndarray:
    """Ranks from 0, equal values share their average rank."""
    _, place, count = np.unique(values, return_inverse=True, return_counts=True)
    return (np.cumsum(count) - (count + 1) / 2)[place]


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    """Rank correlation, NaN if one side is all the same."""
    a, b = _ranks(np.asarray(a)), _ranks(np.asarray(b))
    return float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else math.nan


def pairwise_accuracy(predicted: np.ndarray, actual: np.ndarray, group: np.ndarray) -> float:
    """How often the deck that did better was also rated higher, over all pairs of the same quest and box. Guessing gives
    0.5. Pairs that did equally well do not count, NaN if there are no others."""
    i, j = np.triu_indices(len(group), 1)
    pairs = (group[i] == group[j]) & (actual[i] != actual[j])
    right = (predicted[i] - predicted[j]) * np.sign(actual[i] - actual[j])
    return float(np.mean((right > 0) + 0.5 * (right == 0), where=pairs)) if pairs.any() else math.nan


def _shuffle_slots(x: torch.Tensor, rng: torch.Generator) -> torch.Tensor:
    """The same decks with another order within the front line and within the reserve, which hardly matters in battle:
    more to learn from, and nothing to learn about single slots."""
    order = torch.cat([torch.rand(len(x), size, generator=rng).argsort(1) + first
                       for first, size in ((0, FRONT_SIZE), (FRONT_SIZE, DECK_SIZE - FRONT_SIZE))], dim=1)
    end = QUEST_DIM + DECK_SIZE * SLOT_DIM
    slots = x[:, QUEST_DIM:end].reshape(len(x), DECK_SIZE, SLOT_DIM)
    x = x.clone()
    x[:, QUEST_DIM:end] = slots.gather(1, order[..., None].expand(-1, -1, SLOT_DIM)).reshape(len(x), -1)
    return x


def train_deck_net(
    dataset_path: str | Path, save_path: str | Path = DEFAULT_NET, epochs: int = 30, lr: float = 1e-3, *,
    val_fraction: float = 0.2, batch_size: int = 32, weight_decay: float = 0.1, rank_weight: float = 1.0, seed: int = 0,
    verbose: bool = True,
) -> dict[str, Any]:
    """Train on a file of collect_deck_dataset, save the checkpoint and return the report that is stored in it.

    Whole quests are held back for validation: decks of one quest are so alike that a split by deck would flatter the
    result. The numbers come from the last epoch, so no epoch was picked by them.
    """
    if epochs < 1:
        raise ValueError("epochs must be at least 1")
    with np.load(dataset_path) as data:
        if tuple(data["feature_names"].tolist()) != FEATURE_NAMES:
            raise ValueError(f"{dataset_path} was collected with other deck features; collect it again")
        x, win, score, group = (data[k] for k in ("features", "win_rate", "score", "group"))
        n_eval, policy = int(data["n_eval"]), str(data["policy"])
    rng = np.random.default_rng(seed)
    quests = np.unique(group)
    if len(quests) < 2:
        raise ValueError("training needs decks from at least two quests")
    held_back = rng.permutation(quests)[:min(max(round(len(quests) * val_fraction), 1), len(quests) - 1)]
    is_val = np.isin(group, held_back)
    x, y = torch.from_numpy(x), torch.from_numpy(np.stack([win, score / MAX_SCORE], axis=1)).float()
    groups = torch.from_numpy(group)
    train_rows = np.flatnonzero(~is_val)

    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        net = DeckSynergyNet()
        order_rng = torch.Generator().manual_seed(seed)
        net.fit_scale(x[train_rows])
        if verbose:
            print(f"[DeckNet] {INPUT_DIM} -> 192 -> 128 -> 2 | 파라미터 {net.num_parameters:,}개 | "
                  f"학습 {len(train_rows)}덱, 검증 {int(is_val.sum())}덱 (퀘스트 {len(held_back)}개)")

        def loss_of(rows: np.ndarray, shuffle: bool) -> torch.Tensor:
            batch = _shuffle_slots(x[rows], order_rng) if shuffle else x[rows]
            out, target = net.logits(batch), y[rows]
            loss = nnf.binary_cross_entropy_with_logits(out, target)
            if rank_weight:  # the better deck of a quest should come out on top, the more so the bigger the difference
                gap = target[:, None, 1] - target[None, :, 1]
                pairs = (groups[rows][:, None] == groups[rows][None, :]) & (gap > 0)
                if pairs.any():
                    lead = (out[:, None, 1] - out[None, :, 1])[pairs]
                    loss = loss + rank_weight * (nnf.softplus(-lead) * gap[pairs]).sum() / gap[pairs].sum()
            return loss

        opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=weight_decay)
        train_quests, history = np.setdiff1d(quests, held_back), []
        for epoch in range(epochs):
            net.train()
            # Batches of whole quests, or there would be few pairs to compare
            shuffled = np.concatenate([np.flatnonzero(group == g) for g in rng.permutation(train_quests)])
            total = 0.0
            for rows in np.split(shuffled, range(batch_size, len(shuffled), batch_size)):
                opt.zero_grad()
                loss = loss_of(rows, shuffle=True)
                loss.backward()
                opt.step()
                total += loss.item() * len(rows)
            history.append(total / len(shuffled))
            if verbose and (epoch % 5 == 4 or epoch in (0, epochs - 1)):
                net.eval()
                with torch.inference_mode():
                    val_loss = loss_of(np.flatnonzero(is_val), shuffle=False).item()
                print(f"  epoch {epoch + 1:>3}/{epochs} | 학습 loss {history[-1]:.4f} | 검증 loss {val_loss:.4f}")

    val_win, val_score = net.predict(x[is_val].numpy())
    report = {
        "parameters": net.num_parameters, "input_dim": INPUT_DIM, "epochs": epochs,
        "train_decks": len(train_rows), "val_decks": int(is_val.sum()), "val_quests": len(held_back),
        "train_loss": history,
        "val_mse_win": float(np.mean((val_win - win[is_val]) ** 2)),
        "val_mse_strength": float(np.mean(((val_score - score[is_val]) / MAX_SCORE) ** 2)),
        "val_spearman": spearman(val_score, score[is_val]),
        "val_pairwise_accuracy": pairwise_accuracy(val_score, score[is_val], group[is_val]),
        "policy": policy, "n_eval": n_eval,
    }
    save_deck_net(net, save_path, report)
    if verbose:
        print(f"[검증] MSE 승률 {report['val_mse_win']:.4f}, 강도 {report['val_mse_strength']:.4f} | "
              f"Spearman {report['val_spearman']:.3f} | 같은 퀘스트 안 쌍별 정확도 {report['val_pairwise_accuracy']:.1%} (무작위 50%)")
        print(f"[저장] {save_path}")
    return report


# --- Hybrid search ----------------------------------------------------------------------------------------------

def select_best_deck_with_net(
    roster_servants: Sequence[Servant | db.RosterEntry], roster_ces: Sequence[str], quest_waves: list[list[Enemy]],
    net_path: str | Path = DEFAULT_NET, *, pool_samples: int = 200, top_k: int = 5, n_eval: int = 2,
    policy_path: str | Path | None = None, seed: int = 0, supports: Sequence[Any] = (),
    field_traits: Collection[str] = (), disable_order_change: bool = False,
) -> dict[str, Any]:
    """Rate `pool_samples` decks with the network, play the `top_k` best ones and return the winner.

    `roster_ces` is the inventory: every entry is one copy. With `supports`, in the format of the candidates of
    deck_builder.recommend_support, one of them joins every deck. `field_traits` and `disable_order_change` come from
    quests.load_quest_rules.

    Returns "party" (six servants without CEs, front line first), "ces", "keys", "friend_slot", "predicted" and "actual".
    "candidates" has the same for everything that was played, best first. "actual" is the average of only `n_eval`
    battles, and that of the winner is flattered by having been picked for it.
    """
    if min(pool_samples, top_k, n_eval) < 1:
        raise ValueError("pool_samples, top_k and n_eval must be at least 1")
    net = load_deck_net(net_path)
    runner = PolicyRunner(policy_path or default_policy())
    friends = [db._support_member(spec, f"supports[{i}]") for i, spec in enumerate(supports)]
    pool = propose_decks(_as_roster(roster_servants), roster_ces, quest_waves, pool_samples, np.random.default_rng(seed), friends)

    encoder = DeckEncoder(quest_waves, field_traits)
    started = time.perf_counter()
    features = encoder.encode([p.pair for p in pool])
    encoded = time.perf_counter()
    wins, scores = net.predict(features)
    rated = time.perf_counter()

    played = []
    for i in np.argsort(-scores, kind="stable")[:top_k]:
        deck = pool[i].deck
        ev = db.evaluate_deck(deck, quest_waves, runner, n_eval, seed, field_traits=field_traits,
                              disable_order_change=disable_order_change)
        played.append({
            "party": deck.party, "ces": deck.ce_keys, "keys": deck.keys, "friend_slot": pool[i].friend_slot,
            "predicted": {"win_rate": float(wins[i]), "score": float(scores[i])},
            "actual": {"win_rate": ev.win_rate, "score": ev.score, "avg_turns": ev.avg_turns if ev.win_rate else None,
                       "progress": ev.avg_progress},
        })
    played.sort(key=lambda c: -c["actual"]["score"])
    return played[0] | {
        "candidates": played, "decks_rated": len(pool), "battles": len(played) * n_eval,
        "time_ms": {"encode": (encoded - started) * 1000, "forward": (rated - encoded) * 1000,
                    "verify": (time.perf_counter() - rated) * 1000},
    }


# --- CLI --------------------------------------------------------------------------------------------------------

def _print_recommendation(result: dict[str, Any]) -> None:
    ms = result["time_ms"]
    print(f"[평가] 후보 {result['decks_rated']}덱: 피처 {ms['encode']:.1f}ms + DeckNet {ms['forward']:.2f}ms | "
          f"상위 {len(result['candidates'])}덱 실전 검증 {result['battles']}판 {ms['verify'] / 1000:.1f}초")
    for rank, c in enumerate(result["candidates"], start=1):
        guess, real = c["predicted"], c["actual"]
        turns = f"평균 {real['avg_turns']:.1f}턴" if real["avg_turns"] else f"적 HP {real['progress']:.0%} 제거"
        print(f"  #{rank} 예측 승률 {guess['win_rate']:.0%}, 점수 {guess['score']:.1f} -> 실제 승률 {real['win_rate']:.0%}, "
              f"점수 {real['score']:.1f} ({turns})")
    print("\n[추천 덱]")
    for i, (s, ce) in enumerate(zip(result["party"], result["ces"], strict=True)):
        friend = " [프렌드]" if i == result["friend_slot"] else ""
        print(f"  {'전열' if i < FRONT_SIZE else '후열'} {i % FRONT_SIZE + 1}. {s.name} ({s.class_name}){friend} NP{s.np_level} "
              f"스킬 {'/'.join(map(str, s.skill_levels))} | 예장: {CRAFT_ESSENCES[ce].name if ce else '없음'}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="DeckNet: neural deck builder")
    commands = parser.add_subparsers(dest="command", required=True)
    train = commands.add_parser("train", help="Play random decks in the simulator and train the network on them")
    train.add_argument("--samples", type=int, default=150, help="Decks to play")
    train.add_argument("--dataset", default=None, metavar="NPZ", help="Train on this file of an earlier run instead of playing")
    train.add_argument("--dataset-out", default=None, metavar="NPZ", help="Where to keep the played decks (default: data/deck_dataset_<samples>_s<seed>.npz)")
    train.add_argument("--n-eval", type=int, default=2, help="Battles per deck")
    train.add_argument("--early-prob", type=float, default=0.0, help="Share of quests using early Lv.1-55 accounts and Part 1 story battles")
    train.add_argument("--pool", default="atlas_na_train", choices=("preset", *_POOLS), help="Servants to draw boxes from")
    train.add_argument("--epochs", type=int, default=25)
    train.add_argument("--lr", type=float, default=1e-3)
    train.add_argument("--save", default=DEFAULT_NET, help="Checkpoint to write")
    train.add_argument("--onnx", default=None, metavar="ONNX", help="Also export the network to this file")

    rec = commands.add_parser("recommend", help="Find a deck for a quest")
    rec.add_argument("--quest", default="camelot_gawain", help="Story quest key or Atlas Academy quest phase JSON")
    rec.add_argument("--model", default=DEFAULT_NET, help="DeckNet checkpoint")
    rec.add_argument("--roster", default=None, metavar="JSON", help="Your own servants and CEs (default: a random box)")
    rec.add_argument("--pool-size", type=int, default=18, help="Servants in the random box; unused with --roster")
    rec.add_argument("--supports", default=None, help='Comma-separated friend supports, or "none" (default: the usual ones with Kaleidoscope)')
    rec.add_argument("--samples", type=int, default=200, help="Decks to rate")
    rec.add_argument("--top-k", type=int, default=5, help="Best rated decks to play")
    rec.add_argument("--n-eval", type=int, default=2, help="Battles per deck played")
    for command in (train, rec):
        command.add_argument("--policy", default=None, help="Battle model (default: the newest models/fgo_sim_ppo_v*_best.onnx)")
        command.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def _train(args: argparse.Namespace) -> None:
    dataset = args.dataset
    if dataset is None:
        dataset = collect_deck_dataset(args.samples, args.pool, args.policy, args.seed, out_path=args.dataset_out,
                                       n_eval=args.n_eval, early_prob=args.early_prob, verbose=True)
        print(f"[저장] {dataset}")
    train_deck_net(dataset, args.save, args.epochs, args.lr, seed=args.seed)
    if args.onnx:
        export_deck_net_onnx(load_deck_net(args.save), args.onnx)
        print(f"[저장] {args.onnx}")


def _recommend(args: argparse.Namespace) -> None:
    waves, rules = load_quest(args.quest), load_quest_rules(args.quest)
    if args.roster:
        from orchestrator import load_account  # like deck_builder: also knows "level", "append2" and "ces"

        account, ce_pool = load_account(args.roster)
        roster = [owned.entry for owned in account]
    else:
        roster, ce_pool = sample_box(args.pool_size, "atlas_na_all", np.random.default_rng(args.seed)), list(CRAFT_ESSENCES)
    if args.supports is None:
        supports: Sequence[Any] = FRIEND_SUPPORTS
    else:
        supports = [] if args.supports == "none" else [s.strip() for s in args.supports.split(",") if s.strip()]
    print(f"[퀘스트] {args.quest} ({len(waves)} 웨이브, 총 적 HP {db._total_hp(waves):,})")
    print(f"[로스터] 서번트 {len(roster)}기, 예장 {len(ce_pool)}장, 프렌드 후보 {len(supports)}명")
    print(f"[모델] {args.model} (파라미터 {load_deck_net(args.model).num_parameters:,}개)")
    _print_recommendation(select_best_deck_with_net(
        roster, ce_pool, waves, args.model, pool_samples=args.samples, top_k=args.top_k, n_eval=args.n_eval,
        policy_path=args.policy, seed=args.seed, supports=supports, **rules))


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names such as "Mélusine" on a Korean console
    try:
        (_train if args.command == "train" else _recommend)(args)
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"[오류] {exc}")


if __name__ == "__main__":
    main()
