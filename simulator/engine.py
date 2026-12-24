"""Battle state and turn loop. Deterministic for a given (party, waves, seed, actions)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from . import formulas as F
from .models import (
    CARD_BUFF, CARD_TRAIT, DOT_AMP, FIELD_EFFECTS, INSTANT, NEUTRAL, SHORT_BUFFS, Buff, CardType, Combatant, CommandCard, Effect, EffectType as E, Enemy, MysticCode,
    NoblePhantasm, Servant, Skill, TargetType as T, append2_np, append5_uses, incoming_traits,
    is_debuff,
)

HAND_SIZE = 5
FRONT_SIZE = 3
PARTY_SIZE = 6
MAX_OVERCHARGE = 5
ENEMY_ACTIONS = 3  # per enemy turn, all enemies together


@dataclass(frozen=True)
class CardChoice:
    kind: str  # "card": index into hand, "np": index into party
    index: int


@dataclass
class AttackRecord:
    """One card (or NP) against one enemy."""
    actor_idx: int
    target_idx: int
    card_type: CardType
    is_np: bool
    crit: bool
    damage: int
    np_gain: float
    stars: int
    overkill_hits: int
    special: bool = False  # hit a trait that a special attack NP or buff is aimed at


@dataclass
class TurnResult:
    turn: int
    wave: int
    log: list[str] = field(default_factory=list)  # includes the skills used before the cards
    attacks: list[AttackRecord] = field(default_factory=list)
    total_damage: int = 0
    np_gained: list[float] = field(default_factory=list)  # per servant, from attacks, chains and NP regen
    np_gained_defending: list[float] = field(default_factory=list)
    stars_gained: int = 0  # available next turn
    enemy_nps: int = 0
    wave_cleared: bool = False
    state: str = "ongoing"
    # How many of the 3 chosen cards were gone through before no enemy was left. A servant's face cards that follow its
    # killing card still hit the corpse and count, and so does the card of a stunned servant. Extra attacks do not.
    cards_executed: int = 0


def _buff(e: Effect, turns: float, passive: bool = False) -> Buff:
    return Buff(e.effect_type, e.value, turns, e.times, e.card, passive, e.versus, e.versus_all, e.states, e.sub_effects,
                e.on, e.once, e.grants, e.while_field, e.while_has, e.while_hp, e.hp_scale, e.per_state, e.affinity,
                e.use_rate)


def _converted(e: Effect, unit: Combatant) -> Effect:
    """The effect as `unit` gets it: some servants turn Invincible into something stronger."""
    return replace(e, effect_type=E.SPECIAL_INVULN) if e.effect_type is E.INVULN and unit.has(E.CONVERT_INVULN) else e


class BattleEngine:
    def __init__(self, enable_logging: bool = True) -> None:
        self.enable_logging = enable_logging  # False: TurnResult.log stays empty, everything else is identical

    def reset(
        self, party: Sequence[Servant], waves: Sequence[Sequence[Enemy]], seed: int | None = None,
        mystic_code: MysticCode | None = None, field_traits: Sequence[str] = (),
    ) -> None:
        """`party` is in formation order: the first 3 fight, the rest wait in reserve.

        `field_traits`: what the battlefield is, by Atlas trait name ("fieldSunlight"); see quests.load_quest_field.
        """
        if isinstance(field_traits, str):
            raise ValueError("field_traits must be a list of trait names, not one string")
        if not 1 <= len(party) <= PARTY_SIZE:
            raise ValueError(f"party must have 1 to {PARTY_SIZE} servants")
        if not waves or not all(waves):
            raise ValueError("every battle needs at least one wave, and every wave at least one enemy")
        self.rng = np.random.default_rng(seed)
        self._base_field = frozenset(field_traits)
        self.field_traits: set[str] = set(field_traits)  # as it is now, with what buffs add to it and take away
        self._field_changes = False  # nobody has changed the field so far, so there is nothing to keep track of
        members = [self._battle_copy(s) for s in party]
        self._apply_passives(members)
        self._apply_ce_effects(members)
        self.party = members[:FRONT_SIZE]  # front line; every servant_idx refers to these slots
        self.reserve = members[FRONT_SIZE:]  # keeps HP, NP, buffs and cooldowns, which do not advance here
        self.mystic_code = mystic_code
        self.master_cooldowns = [0] * len(mystic_code.skills) if mystic_code else []
        self.waves = [
            [replace(e, hp=e.max_hp, charge=0, bars_broken=0, broken_this_turn=False,
                     buffs=[replace(b) for b in e.buffs]) for e in wave] for wave in waves
        ]
        for wave in self.waves:
            self._apply_passives(wave)
        self.wave_idx = 0
        self._tell_field()
        self._sync_field()
        self.target_idx = 0
        self.turn = 1
        self.state = "ongoing"  # "ongoing" | "win" | "lose"
        self.stars = 0
        self.hand: list[CommandCard] = []
        self._deck: list[CommandCard] = []
        self._deck_members: list[int] = []
        self._pending_log: list[str] = []
        self._enemy_phase = False  # between the end of the player's turn and the end of the enemy turn
        self._trigger_stars = 0  # made by triggered effects, not handed out yet
        self._fallen: list[tuple[Servant, list[Buff]]] = []  # Guts and death triggers waiting for their log line
        self._deal_hand()

    @staticmethod
    def _battle_copy(s: Servant) -> Servant:
        ce_hp, ce_atk, ce_np = (s.ce.hp, s.ce.atk, s.ce.starting_np) if s.ce else (0, 0, 0.0)
        max_hp = s.max_hp + ce_hp
        return replace(s, max_hp=max_hp, hp=max_hp, atk=s.atk + ce_atk,
                       np=min(ce_np + append2_np(s.append2_level), s.max_np), buffs=[], cooldowns=[0] * len(s.skills),
                       own_np=s.noble_phantasm,
                       append5_uses_left=append5_uses(s.append5_level), append5_used_skills=set())

    @staticmethod
    def _passive_targets(e: Effect, source: Combatant, members: Sequence[Combatant]) -> list[Combatant]:
        return [u for u in members if (e.target is T.ALL_ALLIES or (e.target is T.SELF) == (u is source)) and e.reaches(u)]

    def _apply_passives(self, members: Sequence[Combatant]) -> None:
        for source in members:
            for e in source.passives:
                if self._field_fits(e):
                    for unit in self._passive_targets(e, source, members):
                        unit.buffs.append(_buff(e, -1, passive=True))

    def _apply_ce_effects(self, members: Sequence[Servant]) -> None:
        """Like passives, except that effects with a turn limit are ordinary buffs that run out."""
        for source in members:
            for e in source.ce.effects if source.ce else ():
                timed = e.turns > 0
                if self._field_fits(e):
                    for unit in self._passive_targets(e, source, members):
                        unit.buffs.append(_buff(_converted(e, unit), self._buff_turns(e) if timed else -1, passive=not timed))

    # ---------- field ----------

    def _field_fits(self, e: Effect) -> bool:
        """Whether the field allows this effect; also notes that the field is about to change."""
        if e.needs_field and self.field_traits.isdisjoint(e.needs_field):
            return False
        self._field_changes = self._field_changes or e.effect_type in FIELD_EFFECTS
        return True

    def _tell_field(self) -> None:
        """Units carry their own copy, because buffs that depend on the field are counted unit by unit."""
        now = frozenset(self.field_traits)
        for unit in (*self.party, *self.reserve, *(e for wave in self.waves for e in wave)):
            unit.field_traits = now

    def _sync_field(self) -> None:
        """Work out the field again after buffs came, went or changed places."""
        if not self._field_changes:
            return
        changes = [b for u in (*self.party, *self.enemies) if u.alive for b in u.buffs if b.effect_type in FIELD_EFFECTS]
        now = self._base_field.union(*(b.grants for b in changes if b.effect_type is E.FIELD_ADD)).difference(
            *(b.grants for b in changes if b.effect_type is E.FIELD_REMOVE))
        if now != self.field_traits:
            self.field_traits = set(now)
            self._tell_field()

    @staticmethod
    def _buff_turns(e: Effect, own_turn: bool = True) -> float:
        """Short buffs lose half a turn, unless a trigger gives them outside the turn of the caster's side."""
        return e.turns - 0.5 if own_turn and e.turns > 0 and e.effect_type in SHORT_BUFFS else e.turns

    @property
    def enemies(self) -> list[Enemy]:
        return self.waves[self.wave_idx]

    # ---------- player API ----------

    def set_target(self, enemy_idx: int) -> None:
        self._require_ongoing()
        if not 0 <= enemy_idx < len(self.enemies) or not self.enemies[enemy_idx].alive:
            raise ValueError(f"enemy {enemy_idx} is not a living target")
        self.target_idx = enemy_idx

    def get_valid_skills(self) -> list[tuple[int, int]]:
        if self.state != "ongoing":
            return []
        stars = self._held_stars()
        return [(i, k) for i, s in enumerate(self.party) if s.alive and not s.stunned and not s.has(E.SKILL_SEAL)
                for k, cd in enumerate(s.cooldowns)
                if cd == 0 and s.np >= s.skills[k].min_np and stars >= s.skills[k].min_stars]

    def get_valid_cards(self) -> list[CardChoice]:
        """All 5 hand cards (a stunned servant's card is playable but does nothing) plus ready NPs."""
        if self.state != "ongoing":
            return []
        return [CardChoice("card", i) for i in range(len(self.hand))] + [
            CardChoice("np", i) for i, s in enumerate(self.party)
            if s.alive and not s.stunned and not s.has(E.NP_SEAL) and s.np >= F.FULL_NP and self._can_sacrifice(s)]

    def _can_sacrifice(self, s: Servant) -> bool:
        """False for a servant whose NP takes an ally's life (Chen Gong) while nobody else in front could give it."""
        return not s.has(E.NP_NEEDS_ALLY) or any(
            u.alive and u is not s and not u.matches(("cantBeSacrificed",)) for u in self.party)

    def get_valid_actions(self) -> dict[str, list]:
        """Everything playable now. Entries are the arguments of the method they belong to:

        skills -> use_skill(*a), master_skills -> use_master_skill(*a), order_changes -> order_change(*a),
        targets -> set_target(*a); execute_cards takes any 3 different entries of cards.
        """
        allies = [i for i, s in enumerate(self.party) if s.alive]

        def picks(skill: Skill) -> Sequence[int | None]:
            return allies if self._needs_ally(skill) else (None,)

        return {
            "skills": [(i, k, a) for i, k in self.get_valid_skills() for a in picks(self.party[i].skills[k])],
            "master_skills": [(k, a) for k in self.get_valid_master_skills() for a in picks(self.mystic_code.skills[k])],
            "order_changes": self.get_valid_order_changes(),
            "targets": [(i,) for i, e in enumerate(self.enemies) if e.alive] if self.state == "ongoing" else [],
            "cards": self.get_valid_cards(),
        }

    def get_state_snapshot(self) -> dict:
        """What the player can see, as plain JSON-ready data that later turns do not change."""
        def unit(u: Combatant) -> dict:
            return {
                "name": u.name, "class_name": u.class_name, "attribute": u.attribute, "traits": sorted(u.traits),
                "hp": u.hp, "max_hp": u.effective_max_hp, "atk": u.atk,
                "buffs": [{"type": b.effect_type.value, "value": b.value, "turns": b.turns, "times": b.times,
                           "card": b.card and b.card.value, "passive": b.passive, "versus": list(b.versus or b.grants)} for b in u.buffs],
            }

        def ally(s: Servant) -> dict:
            return unit(s) | {"np": s.np, "max_np": s.max_np, "cooldowns": list(s.cooldowns), "np_card": s.noble_phantasm.card_type.value,
                              "ce": s.ce.name if s.ce else None}

        deck_left = Counter(f"{c.servant_idx}{c.card_type.value}" for c in self._deck)
        return {
            "turn": self.turn, "wave": self.wave_idx, "wave_count": len(self.waves), "state": self.state,
            "target_idx": self.target_idx, "field_traits": sorted(self.field_traits),
            "party": [ally(s) for s in self.party],
            "reserve": [ally(s) for s in self.reserve],
            "enemies": [unit(e) | {
                "charge": e.charge, "charge_max": e.charge_max,
                "break_bars_remaining": e.break_bars_remaining,
                "total_bars": e.total_bars,
                "break_bars": list(e.break_bars[e.bars_broken:]),
            } for e in self.enemies],
            "hand": [{"servant_idx": c.servant_idx, "card_type": c.card_type.value, "stars": c.stars} for c in self.hand],
            "deck_left": dict(sorted(deck_left.items())),  # cards still to come before the reshuffle, e.g. {"0B": 2}
            "master_cooldowns": list(self.master_cooldowns),
        }

    def get_np_choices(self, servant_idx: int, skill_idx: int) -> list[NoblePhantasm]:
        """What a skill that changes the user's NP can change it to, the servant's own NP first; empty for other skills."""
        s = self.party[servant_idx]
        changes = s.np_variants and any(e.effect_type is E.NP_CHANGE for e in s.skills[skill_idx].effects)
        return [s.own_np, *s.np_variants] if changes else []

    def get_skill_choices(self, servant_idx: int, skill_idx: int) -> list[int]:
        """The options that a skill asks its user to pick from and that can be paid for now; empty for other skills."""
        effects = self.party[servant_idx].skills[skill_idx].effects
        last = max((e.choice for e in effects if e.choice is not None), default=-1)
        return [i for i in range(last + 1) if self._choice_cost(effects, i) <= self._held_stars()]

    @staticmethod
    def _choice_cost(effects: Sequence[Effect], choice: int) -> int:
        """Critical stars that an option takes."""
        return sum(int(e.value) for e in effects if e.choice == choice and e.effect_type is E.STAR_LOSS)

    def _default_choice(self, effects: Sequence[Effect], foe: Combatant, stars: int) -> int | None:
        """The option that is taken when nobody says which: the first one that does something, can be paid for and is not
        aimed at another kind of enemy than the target. None if no option can be paid for."""
        options = [i for i in sorted({e.choice for e in effects if e.choice is not None})
                   if self._choice_cost(effects, i) <= stars]
        fitting = (i for i in options if all(
            foe.matches(e.versus, e.versus_all) for e in effects if e.choice == i and e.versus))
        return next(fitting, options[0] if options else None)

    def use_skill(
        self, servant_idx: int, skill_idx: int, ally_target_idx: int | None = None, np_choice: int | None = None,
        choice: int | None = None,
    ) -> list[str]:
        """`np_choice` is an index into get_np_choices. Without it the skill takes the first NP of another card type, or
        leaves the NP alone if there is none. `choice` is one of get_skill_choices, see _default_choice without it."""
        if (servant_idx, skill_idx) not in self.get_valid_skills():
            raise ValueError(f"skill {skill_idx} of servant {servant_idx} is not usable")
        actor = self.party[servant_idx]
        skill = actor.skills[skill_idx]
        if np_choice is not None:
            if np_choice not in range(len(self.get_np_choices(servant_idx, skill_idx))):
                raise ValueError(f"{skill.name} has no NP choice {np_choice}")
            skill = replace(skill, effects=tuple(
                replace(e, value=np_choice) if e.effect_type is E.NP_CHANGE else e for e in skill.effects))
        if choice is not None and choice not in self.get_skill_choices(servant_idx, skill_idx):
            raise ValueError(f"{skill.name} cannot take option {choice} now")
        np_before, stars_before = actor.np, self._held_stars()
        log = self._run_skill(skill, servant_idx, ally_target_idx, actor.name, choice)
        # A skill without cooldown can be repeated only if it used up some of what it needs. Otherwise nothing
        # would ever stop it, so it rests until the next turn.
        paid = (skill.min_np > 0 and actor.np < np_before) or (skill.min_stars > 0 and self._held_stars() < stars_before)
        cd = skill.cooldown or (0 if paid else 1)
        if cd > 1 and actor.append5_uses_left > 0 and skill_idx not in actor.append5_used_skills:
            cd -= 1
            actor.append5_uses_left -= 1
            actor.append5_used_skills.add(skill_idx)
        actor.cooldowns[skill_idx] = cd
        return log

    def get_valid_master_skills(self) -> list[int]:
        """Ready Mystic Code skills, except Order Change (see get_valid_order_changes)."""
        return [k for k in self._ready_master_skills() if k != self._order_change_skill()]

    def use_master_skill(self, skill_idx: int, ally_target_idx: int | None = None) -> list[str]:
        if skill_idx not in self.get_valid_master_skills():
            raise ValueError(f"master skill {skill_idx} is not usable")
        skill = self.mystic_code.skills[skill_idx]
        log = self._run_skill(skill, None, ally_target_idx, "Master")
        self.master_cooldowns[skill_idx] = skill.cooldown
        return log

    def get_valid_order_changes(self) -> list[tuple[int, int]]:
        if self._order_change_skill() not in self._ready_master_skills():
            return []
        return [(f, b) for f, s in enumerate(self.party) if s.alive for b in range(len(self.reserve))]

    def order_change(self, front_idx: int, back_idx: int) -> list[str]:
        """Swap party[front_idx] with reserve[back_idx]. The newcomer can act and use skills this turn.

        Dealt cards stay dealt: the slot's cards turn into the newcomer's cards at the same deck position.
        """
        if (front_idx, back_idx) not in self.get_valid_order_changes():
            raise ValueError(f"cannot order change front {front_idx} with back {back_idx}")
        old, new = self.party[front_idx], self.reserve[back_idx]
        self.party[front_idx], self.reserve[back_idx] = new, old
        self._sync_field()
        self._inherit_cards(front_idx)
        self._unlock_hand()
        self._retype_hand()

        if any(c.servant_idx == front_idx for c in self.hand):
            self._reshare_stars()

        k = self._order_change_skill()
        self.master_cooldowns[k] = self.mystic_code.skills[k].cooldown
        log = [f"[Skill] Master: Order Change, {old.name} <-> {new.name}"]
        self._pending_log += log
        return log

    def execute_cards(self, card_choices: list[CardChoice]) -> TurnResult:
        self._require_ongoing()
        if len(card_choices) != 3 or len(set(card_choices)) != 3:
            raise ValueError("choose exactly 3 different cards")
        valid = self.get_valid_cards()
        if any(c not in valid for c in card_choices):
            raise ValueError(f"invalid card choice in {card_choices}")

        n = len(self.party)
        result = TurnResult(self.turn, self.wave_idx, self._pending_log, np_gained=[0.0] * n,
                            np_gained_defending=[0.0] * n)
        self._pending_log = []
        self._player_attacks(card_choices, result)
        self._process_breaks(result.log)
        result.wave_cleared = not any(e.alive for e in self.enemies)
        for i, s in enumerate(self.party):
            self._roll_uses(s)
            if s.alive and (regen := s.total(E.NP_REGEN)):
                result.np_gained[i] += self._add_np(s, regen)
            if s.alive:
                result.stars_gained += int(s.total(E.STAR_REGEN))
            self._turn_end_hp(s, result)
        self._enemy_phase = True
        self._tick_buffs(self.party, result.log)
        for s in self.party:
            if not s.stunned and not s.has(E.SKILL_SEAL):
                s.cooldowns = [max(cd - 1, 0) for cd in s.cooldowns]
        self.master_cooldowns = [max(cd - 1, 0) for cd in self.master_cooldowns]

        if not result.wave_cleared:
            self._enemy_turn(result)
            for e in self.enemies:
                self._roll_uses(e)
                self._turn_end_hp(e, result)
            self._process_breaks(result.log)
            self._clear_corpses(result.log)
            result.wave_cleared = not any(e.alive for e in self.enemies) and any(
                s.alive for s in (*self.party, *self.reserve))
        self._end_turn(result)
        if not self.enable_logging:
            result.log.clear()
        return result

    # ---------- player attack ----------

    def _player_attacks(self, choices: list[CardChoice], result: TurnResult) -> None:
        cards = [self.hand[c.index] if c.kind == "card"
                 else CommandCard(c.index, self.party[c.index].noble_phantasm.card_type) for c in choices]
        types = [c.card_type for c in cards]
        can_act = [not self.party[c.servant_idx].stunned for c in cards]
        chain = types[0] if len(set(types)) == 1 and all(can_act) else None
        brave = len({c.servant_idx for c in cards}) == 1 and all(can_act)
        mighty = len(set(types)) == 3 and all(can_act)
        first = types[0]  # counts even if its servant is stunned
        self._chain_bonus(chain, cards, result)

        plays = [(c, choice.kind == "np", pos) for pos, (c, choice) in enumerate(zip(cards, choices), start=1)]
        if brave:
            plays.append((CommandCard(cards[0].servant_idx, CardType.EXTRA), False, 4))
        previous, nps_in_a_row = None, 0
        for card, is_np, pos in plays:
            # Consecutive face cards of one servant stay on their target even after it dies (overkill).
            # Corpses are cleared before anything else, and nothing more happens once no enemy is left.
            combo = previous == card.servant_idx and not is_np
            previous = None if is_np else card.servant_idx
            if not combo:
                self._clear_corpses(result.log)
                if not any(e.alive for e in self.enemies):
                    break
            result.cards_executed = min(pos, len(choices))
            if not self.party[card.servant_idx].alive:
                result.log.append(f"[Card] {self.party[card.servant_idx].name} is defeated")
            elif self.party[card.servant_idx].stunned:
                result.log.append(f"[Card] {self.party[card.servant_idx].name} is stunned")
            elif is_np and not self._can_sacrifice(self.party[card.servant_idx]):  # the ally fell after the cards were chosen
                result.log.append(f"[Card] {self.party[card.servant_idx].name} has nobody to sacrifice")
            elif is_np:
                self._use_np(card.servant_idx, result, nps_in_a_row)
                nps_in_a_row += 1
            else:
                nps_in_a_row = 0
                crit = card.card_type is not CardType.EXTRA and self.rng.random() < F.crit_chance(card.stars)
                actor, targets = self.party[card.servant_idx], [self.enemies[self.target_idx]]
                self._attack_triggers(actor, E.TRIGGER_BEFORE_ATTACK, targets, card.card_type, crit, False, result.log)
                self._attack(card.servant_idx, self.target_idx, card.card_type, pos, result, first=first,
                             mighty=mighty, crit=crit, buster_chain=chain is CardType.BUSTER,
                             same_color=chain is not None)
                actor.spend({E.ATK_UP, E.POWER_UP, CARD_BUFF[card.card_type]} | ({E.CRIT_DMG_UP} if crit else set()),
                            card.card_type, targets, self._attack_traits(card.card_type, crit, False))
                self._attack_triggers(actor, E.TRIGGER_ON_ATTACK, targets, card.card_type, crit, False, result.log)
                self._hit_triggers(targets, actor, card.card_type, crit, False, result.log)
        self._clear_corpses(result.log)

    def _clear_corpses(self, log: list[str]) -> None:
        """Trigger enemy Guts and death effects, then move the target off a dead enemy."""
        for i, e in enumerate(self.enemies):
            if e.alive or e.break_bars_remaining > 0:
                continue
            if self._try_guts(e):
                log.append(f"[Enemy] {e.name}#{i} GUTS, HP {e.hp:,}")
                self._fire(e, self._triggers(e, E.TRIGGER_ON_GUTS), log)
            elif dying := self._triggers(e, E.TRIGGER_ON_DEATH):
                e.buffs = []  # corpses are looked at again
                self._fire(e, dying, log)
        self._sync_field()
        self._retarget()

    def _process_breaks(self, log: list[str]) -> None:
        """Advance any enemy whose current HP bar reached 0 to its next break bar."""
        broke_any = False
        for i, e in enumerate(self.enemies):
            if e.hp == 0 and e.break_bars_remaining > 0:
                bar_idx = e.bars_broken
                next_hp = e.break_bars[bar_idx]
                e.bars_broken += 1
                e.max_hp = next_hp
                e.hp = next_hp
                e.broken_this_turn = False
                broke_any = True
                log.append(f"[Break] {e.name}#{i} bar broken! HP {e.hp:,} ({e.break_bars_remaining} left)")
                if bar_idx < len(e.break_effects) and e.break_effects[bar_idx]:
                    foe = next((s for s in self.party if s.alive), self.party[0])
                    self._apply_effects(e.break_effects[bar_idx], e, self.enemies, self.party, e, foe, log)
        if broke_any:
            self._retarget()

    def _chain_bonus(self, chain: CardType | None, cards: list[CommandCard], result: TurnResult) -> None:
        """Color chains pay out before the first attack."""
        if chain is CardType.ARTS:
            for i in sorted({c.servant_idx for c in cards}):
                result.np_gained[i] += self._add_np(self.party[i], F.ARTS_CHAIN_NP)
            result.log.append(f"[Chain] Arts chain: NP +{F.ARTS_CHAIN_NP:.0f}%")
        elif chain is CardType.QUICK:
            result.stars_gained += F.QUICK_CHAIN_STARS
            result.log.append(f"[Chain] Quick chain: stars +{F.QUICK_CHAIN_STARS}")
        elif chain is CardType.BUSTER:
            result.log.append("[Chain] Buster chain")

    def _use_np(self, servant_idx: int, result: TurnResult, nps_before: int) -> None:
        actor = self.party[servant_idx]
        overcharge = min(int(actor.np // F.FULL_NP) + nps_before + int(actor.total(E.OVERCHARGE_UP)), MAX_OVERCHARGE)
        np_ = actor.noble_phantasm.at_overcharge(overcharge)
        actor.spend({E.OVERCHARGE_UP}, np_.card_type, [])
        actor.np = 0.0
        result.log.append(f"[NP] {actor.name}: {np_.name}{f' (OC {overcharge})' if overcharge > 1 else ''}")
        result.stars_gained = max(result.stars_gained + self._apply_effects(
            np_.pre_effects, actor, self.party, self.enemies, actor, self.enemies[self.target_idx], result.log), 0)
        if np_.damage_mult:
            targets = [self.target_idx]
            if np_.is_aoe:
                targets = [i for i, e in enumerate(self.enemies) if e.alive] or targets
            hit = [self.enemies[t] for t in targets]
            self._attack_triggers(actor, E.TRIGGER_BEFORE_ATTACK, hit, np_.card_type, False, True, result.log)
            for t in targets:
                self._attack(servant_idx, t, np_.card_type, 1, result, np_=np_)
            actor.spend({E.ATK_UP, E.POWER_UP, CARD_BUFF[np_.card_type], E.NP_DMG_UP}, np_.card_type, hit,
                        self._attack_traits(np_.card_type, False, True))
            self._attack_triggers(actor, E.TRIGGER_ON_ATTACK, hit, np_.card_type, False, True, result.log)
        result.stars_gained = max(result.stars_gained + self._apply_effects(
            np_.effects, actor, self.party, self.enemies, actor, self.enemies[self.target_idx], result.log), 0)
        if np_.damage_mult:
            self._hit_triggers(hit, actor, np_.card_type, False, True, result.log)

    def _attack(
        self, servant_idx: int, target_idx: int, card: CardType, pos: int, result: TurnResult, *,
        first: CardType | None = None, mighty: bool = False, crit: bool = False, buster_chain: bool = False,
        same_color: bool = False, np_: NoblePhantasm | None = None,
    ) -> None:
        actor, target, is_np = self.party[servant_idx], self.enemies[target_idx], np_ is not None
        self._roll_uses(actor)
        self._roll_uses(target)
        attack = self._attack_traits(card, crit, is_np)
        mods = self._battle_mods(actor, target, card, attack, is_np and np_.ignore_def)
        card_mod = mods["card_mod"]
        special = self._special_buff(actor, target)
        if is_np:
            hits = np_.hits
            base_np_gain = actor.np_gain if np_.np_gain is None else np_.np_gain
            special_mult = self._special_mult(
                actor if np_.special_own else target, np_.special_traits, np_.special_mult, np_.special_per_state,
                np_.special_state_limit, np_.special_all)
            special = special or special_mult != 1
            damage = F.np_damage(actor.atk, card, np_.damage_mult + self._hp_low_bonus(actor, np_.hp_low_mult),
                                 np_dmg_mod=actor.np_dmg_mod(target), special_mult=special_mult, **mods)
        else:
            hits = actor.hits[card]
            if (repeats := int(actor.total(E.MULTI_HIT, card, target, attack))) > 1:
                hits = tuple(h for h in hits for _ in range(repeats))
            base_np_gain = actor.card_np_gain.get(card, actor.np_gain)
            damage = F.card_damage(actor.atk, card, pos, first_card=first, mighty=mighty, crit=crit,
                                   crit_mod=actor.crit_mod(card, target), same_color=same_color,
                                   buster_chain=buster_chain, **mods)
        damage = 0 if self._blocked(actor, target) else int(damage)

        was_alive = target.alive
        np_gain_mod = actor.total(E.NP_GAIN_UP, card, target, attack)
        np_mod = F.ENEMY_NP_MOD.get(target.class_name, 1.0) if target.np_mod is None else target.np_mod
        star_mod = F.ENEMY_STAR_MOD.get(target.class_name, 0.0) if target.star_mod is None else target.star_mod
        star_mod += actor.total(E.STAR_DROP_UP, card, target, attack) - actor.total(E.STAR_DROP_DOWN, card, target, attack)
        np_gain, stars, overkill_hits = 0.0, 0, 0
        for hit in F.split_damage(damage, hits):
            target.hp -= hit
            overkill = target.hp <= 0  # the killing hit counts too
            overkill_hits += overkill
            np_gain += F.np_gain_per_hit(base_np_gain, card, pos, first_card=first, mighty=mighty, card_mod=card_mod,
                                         np_gain_mod=np_gain_mod, crit=crit, overkill=overkill, enemy_server_mod=np_mod)
            rate = F.star_rate_per_hit(actor.star_rate, card, pos, first_card=first, mighty=mighty, card_mod=card_mod,
                                       enemy_star_mod=star_mod, crit=crit, overkill=overkill)
            stars += int(rate) + (self.rng.random() < rate % 1)
        target.hp = max(target.hp, 0)
        broke = False
        if was_alive and target.hp == 0 and target.break_bars_remaining > 0:
            target.broken_this_turn = True
            broke = True

        np_gain = self._add_np(actor, np_gain)
        result.np_gained[servant_idx] += np_gain
        result.stars_gained += stars
        result.total_damage += damage
        result.attacks.append(AttackRecord(servant_idx, target_idx, card, is_np, crit, damage, np_gain, stars,
                                           overkill_hits, special))
        if self.enable_logging:
            status = " (BREAK!)" if broke else (" (defeated)" if was_alive and not target.alive else f" (HP {target.hp:,})")
            result.log.append(
                f"[{'NP' if is_np else 'Card'}] {actor.name} {card.value} -> {target.name}#{target_idx}: {damage:,} dmg"
                f"{' CRIT' if crit else ''}{' SPECIAL' if special else ''}, NP +{np_gain:.2f}%, stars +{stars}"
                f"{f', overkill x{overkill_hits}' if overkill_hits else ''}"
                f"{status}")

    # ---------- enemy turn ----------

    def _enemy_turn(self, result: TurnResult) -> None:
        # Three actions are shared out one by one, up to each enemy's own limit. The real order depends on AI scripts.
        slots = [i for n in range(ENEMY_ACTIONS) for i, e in enumerate(self.enemies) if e.alive and n < e.max_actions]
        used_np = set()
        for i in slots[:ENEMY_ACTIONS]:
            enemy = self.enemies[i]
            living = [k for k, s in enumerate(self.party) if s.alive]
            if not living:
                return
            if not enemy.alive:  # by its own skill or NP
                continue
            if enemy.stunned:
                result.log.append(f"[Enemy] {enemy.name}#{i} is stunned")
                continue
            is_np = 0 < enemy.charge_max <= enemy.charge and not enemy.has(E.NP_SEAL)
            if (enemy.skills and not is_np and not enemy.has(E.SKILL_SEAL)
                    and self.rng.random() < enemy.skill_chance):
                self._enemy_skill(enemy, i, living, result)
                continue
            pool = [k for k in living if self.party[k].has(E.TAUNT)] or living
            main = pool[self.rng.integers(len(pool))]
            card = enemy.np_card if is_np else enemy.cards[self.rng.integers(len(enemy.cards))]
            self._roll_uses(enemy)
            chance = (enemy.crit_rate + enemy.total(E.CRIT_CHANCE_UP) - enemy.total(E.CRIT_CHANCE_DOWN)
                      - self.party[main].total(E.CRIT_CHANCE_RESIST))
            crit = not is_np and self.rng.random() < round(chance, 6)
            victims = living if is_np and enemy.np_aoe else [main]
            hit = [self.party[k] for k in victims]
            self._attack_triggers(enemy, E.TRIGGER_BEFORE_ATTACK, hit, card, crit, is_np, result.log)
            for k in victims:
                self._enemy_hit(enemy, i, k, is_np, card, crit, result)
                self._fall_triggers(result.log)
            self._attack_triggers(enemy, E.TRIGGER_ON_ATTACK, hit, card, crit, is_np, result.log)
            if is_np:
                enemy.charge = 0
                used_np.add(i)
                result.enemy_nps += 1
                self._apply_effects(enemy.np_effects, enemy, self.enemies, self.party, enemy, self.party[main], result.log)
            self._hit_triggers(hit, enemy, card, crit, is_np, result.log)
        for i, enemy in enumerate(self.enemies):
            if i not in used_np and not enemy.has(E.NP_SEAL):
                # A use is only spent on a tick that there is to hold back
                slow = enemy.consume(E.CHARGE_SLOW) if enemy.charge < enemy.charge_max else None
                enemy.charge = min(enemy.charge + (max(1 - int(slow.value), 0) if slow else 1), enemy.charge_max)

    def _enemy_skill(self, enemy: Enemy, enemy_idx: int, living: list[int], result: TurnResult) -> None:
        skill = enemy.skills[self.rng.integers(len(enemy.skills))]
        allies = [e for e in self.enemies if e.alive]
        ally = allies[self.rng.integers(len(allies))] if self._needs_ally(skill) else enemy
        foe = self.party[living[self.rng.integers(len(living))]]
        result.log.append(f"[Enemy Skill] {enemy.name}#{enemy_idx}: {skill.name}")
        # Stars are the player's, so what an enemy effect does to them is dropped
        self._apply_effects(skill.effects, enemy, self.enemies, self.party, ally, foe, result.log)

    def _enemy_hit(
        self, enemy: Enemy, enemy_idx: int, servant_idx: int, is_np: bool, card: CardType, crit: bool, result: TurnResult,
    ) -> None:
        target = self.party[servant_idx]
        self._roll_uses(target)
        mods = self._battle_mods(enemy, target, card, self._attack_traits(card, crit, is_np))
        special = self._special_buff(enemy, target)
        if is_np:
            special_mult = self._special_mult(
                enemy if enemy.np_special_own else target, enemy.np_special_traits, enemy.np_special_mult,
                enemy.np_special_per_state, enemy.np_special_state_limit, enemy.np_special_all)
            special = special or special_mult != 1
            damage = F.np_damage(enemy.atk, card, enemy.np_mult + self._hp_low_bonus(enemy, enemy.np_hp_low_mult),
                                 np_dmg_mod=enemy.np_dmg_mod(target), special_mult=special_mult, **mods)
        else:
            damage = F.card_damage(enemy.atk, card, 1, crit=crit, crit_mod=enemy.crit_mod(card, target), **mods)
        blocked = self._blocked(enemy, target)
        damage = 0 if blocked else int(damage)
        target.hp = max(target.hp - damage, 0)

        note = f" ({blocked.effect_type.value})" if blocked else ""
        if fall := self._servant_fall(target):
            note = f" ({fall})"
        gain = 0.0
        if target.alive:
            np_mod = F.ENEMY_NP_MOD.get(enemy.class_name, 1.0) if enemy.def_np_mod is None else enemy.def_np_mod
            gain = self._add_np(target, F.defensive_np_gain(
                target.np_gain_def, enemy.hits, target.total(E.NP_GAIN_UP), np_mod,
                target.total(E.DEF_NP_GAIN_UP)))
            result.np_gained_defending[servant_idx] += gain
        if self.enable_logging:
            result.log.append(
                f"[Enemy{' NP' if is_np else ''}] {enemy.name}#{enemy_idx} {card.value} -> {target.name}: {damage:,} dmg"
                f"{' CRIT' if crit else ''}{' SPECIAL' if special else ''}{note}, HP {target.hp:,}, NP +{gain:.2f}%")

    @staticmethod
    def _blocked(attacker: Combatant, target: Combatant) -> Buff | None:
        """The buff that stops this attack. One use is spent even when the attacker pierces it."""
        buff = target.consume(E.SPECIAL_INVULN) or target.consume(E.INVULN) or target.consume(E.EVADE)
        if buff is None:
            return None
        if buff.effect_type is E.SPECIAL_INVULN:
            pierced = attacker.has(E.IGNORE_SPECIAL_INVULN)
        else:
            pierced = attacker.has(E.IGNORE_INVULN) or attacker.has(
                E.SURE_HIT if buff.effect_type is E.EVADE else E.IGNORE_SPECIAL_INVULN)
        return None if pierced else buff

    @staticmethod
    def _special_buff(attacker: Combatant, target: Combatant) -> bool:
        return any(b.versus and b.effect_type is E.POWER_UP and target.matches(b.versus, b.versus_all)
                   and attacker.active(b) for b in attacker.buffs)

    @staticmethod
    def _special_mult(
        unit: Combatant, traits: tuple[str, ...], mult: float, per_state: float, limit: int, need_all: bool = False,
    ) -> float:
        """Multiplier of a special attack NP; 1 if `unit`, the target or for some NPs the user, lacks the traits."""
        if (mult == 1 and not per_state) or not unit.matches(traits, need_all):
            return 1.0
        return mult + per_state * min(unit.count_states(traits), limit) if per_state else mult

    @staticmethod
    def _class_mod(attacker: Combatant, target: Combatant) -> float | None:
        """Class advantage of an attack while buffs change it, None while none does. The attacker's come first, and the
        newest buff before the older ones, as in Chaldea."""
        mod = None
        for unit, side, other in ((attacker, "by", target), (target, "on", attacker)):
            for b in reversed(unit.buffs):
                if b.effect_type is not E.CLASS_AFFINITY or not unit.active(b):
                    continue
                for when, own, foe, rate, how in b.affinity:
                    if (when, own, foe) == (side, unit.class_name, other.class_name):
                        usual = F.class_advantage(attacker.class_name, target.class_name) if mod is None else mod
                        mod = rate if how == "force" else min(rate, usual) if how == "min" else max(rate, usual)
        return mod

    @staticmethod
    def _hp_low_bonus(user: Combatant, mult: float) -> float:
        """What an NP that hits harder at low HP adds to its damage multiplier."""
        return mult * (1 - user.hp / user.effective_max_hp) if mult else 0.0

    def _battle_mods(
        self, attacker: Combatant, target: Combatant, card: CardType, attack: Collection[str], ignore_def: bool = False,
    ) -> dict:
        """Damage inputs shared by both sides. Ignoring defence still profits from defence downs."""
        ignore_def = ignore_def or attacker.has(E.IGNORE_DEF)
        def_up = 0 if ignore_def else target.total(E.DEF_UP, foe=attacker)
        cut = 0 if attacker.has(E.IGNORE_DAMAGE_CUT) else target.total(E.DAMAGE_CUT, card, attack=attack)
        return dict(atk_class=attacker.class_name, def_class=target.class_name,
                    class_mod=self._class_mod(attacker, target), atk_attr=attacker.attribute, def_attr=target.attribute,
                    atk_mod=attacker.total(E.ATK_UP, foe=target) - attacker.total(E.ATK_DOWN, foe=target),
                    def_mod=def_up - target.total(E.DEF_DOWN, foe=attacker), card_mod=attacker.card_mod(card, target, attack),
                    power_mod=attacker.total(E.POWER_UP, card, target, attack),
                    flat_damage=attacker.total(E.DAMAGE_PLUS) - cut + target.total(E.DAMAGE_TAKEN_PLUS),
                    rand=F.damage_roll(self.rng))

    def _roll_uses(self, unit: Combatant) -> None:
        """Decide which of the buffs that only work some of the time do now."""
        for b in unit.buffs:
            if b.use_rate < 1:
                b.idle = self.rng.random() >= b.use_rate

    def _try_guts(self, unit: Combatant) -> bool:
        if unit.alive or (isinstance(unit, Enemy) and unit.break_bars_remaining > 0):
            return False
        self._roll_uses(unit)
        if not (guts := unit.consume(E.GUTS, E.GUTS_RATE)):
            return False
        share = unit.effective_max_hp if guts.effect_type is E.GUTS_RATE else 1
        unit.hp = min(max(int(round(guts.value * share, 6)), 1), unit.effective_max_hp)
        return True

    def _servant_fall(self, servant: Servant) -> str:
        """What happens at 0 HP: "GUTS", "defeated", or "" while still alive. _fall_triggers has to follow."""
        if servant.alive:
            return ""
        if self._try_guts(servant):
            self._fallen.append((servant, self._triggers(servant, E.TRIGGER_ON_GUTS)))
            return "GUTS"
        self._fallen.append((servant, self._triggers(servant, E.TRIGGER_ON_DEATH)))
        servant.np, servant.buffs = 0.0, []
        servant.sync_np()
        self._sync_field()
        return "defeated"

    @staticmethod
    def _dot_damage(unit: Combatant) -> int:
        """HP lost at the end of a turn: burn, poison and curse are each raised by their own amplifier."""
        damage = 0
        for kind, amp in DOT_AMP.items():
            if value := unit.total(kind):
                damage += int(round(value * max(1 + unit.total(amp), 0), 6) if amp else value)
        return damage

    # ---------- triggered effects ----------

    @staticmethod
    def _triggers(unit: Combatant, kind: E) -> list[Buff]:
        return [b for b in unit.buffs if b.effect_type is kind]

    def _fire(
        self, holder: Combatant, triggers: Sequence[Buff], log: list[str], foes_hit: Sequence[Combatant] | None = None,
    ) -> None:
        """Run triggered buffs, for an attack once per enemy hit. However many that are, it costs one use.

        `triggers` is a list made beforehand, so buffs given by a trigger never run in the same round.
        """
        if not triggers:
            return
        ours = any(s is holder for s in self.party)
        allies, others = (self.party, self.enemies) if ours else (self.enemies, self.party)
        if foes_hit is None:
            foes_hit = [self.enemies[self.target_idx] if ours else next((s for s in others if s.alive), others[0])]
        used = []
        outcomes = [[] for _ in triggers]
        for n, foe in enumerate(foes_hit):
            for b, outcome in zip(triggers, outcomes):
                if (n and b.once) or (b.versus and not foe.matches(b.versus, b.versus_all)) or (
                        b.value and self.rng.random() >= b.value):
                    continue
                if not any(b is u for u in used):
                    used.append(b)
                log.append(f"[Trigger] {holder.name}: {b.effect_type.value}")
                stars = self._apply_effects(b.sub_effects, holder, allies, others, holder, foe, log, outcome, repeat=n > 0)
                if ours:
                    self._trigger_stars += stars
        for b in used:
            if b.times is not None:
                b.times -= 1
        holder.buffs = [b for b in holder.buffs if b.times != 0]

    def _attack_triggers(
        self, attacker: Combatant, kind: E, foes_hit: list[Combatant], card: CardType, crit: bool, is_np: bool,
        log: list[str],
    ) -> None:
        """Triggers of `attacker` that fit the attack. NPs hit the chosen target first."""
        if found := self._triggers(attacker, kind):
            attack = self._attack_traits(card, crit, is_np)
            main = self.enemies[self.target_idx]
            self._fire(attacker, [b for b in found if self._fits(b, card, attack)], log,
                       sorted(foes_hit, key=lambda u: u is not main))

    def _hit_triggers(
        self, victims: Sequence[Combatant], attacker: Combatant, card: CardType, crit: bool, is_np: bool, log: list[str],
    ) -> None:
        for unit in victims:
            if unit.alive and (found := self._triggers(unit, E.TRIGGER_ON_HIT)):
                attack = self._attack_traits(card, crit, is_np)
                self._fire(unit, [b for b in found if self._fits(b, card, attack)], log, [attacker])

    @staticmethod
    def _attack_traits(card: CardType, crit: bool, is_np: bool) -> set[str]:
        return {CARD_TRAIT[card], "cardNP" if is_np else "faceCard"} | ({"criticalHit"} if crit else set())

    @staticmethod
    def _fits(b: Buff, card: CardType, attack: Collection[str]) -> bool:
        return (b.card is None or b.card is card) and (not b.on or not attack.isdisjoint(b.on))

    def _fall_triggers(self, log: list[str]) -> None:
        """Guts and death triggers of servants, held back until the log tells about the fall."""
        while self._fallen:
            servant, triggers = self._fallen.pop(0)
            self._fire(servant, triggers, log)

    # ---------- turn flow ----------

    def _turn_end_hp(self, unit: Combatant, result: TurnResult) -> None:
        """HP regen, then curse, burn and poison at the end of the unit's own turn; they cannot kill once the wave is cleared."""
        if not unit.alive:
            return
        unit.heal(unit.total(E.HP_REGEN))
        if not (drain := self._dot_damage(unit)):
            return
        unit.hp = max(unit.hp - drain, 1 if result.wave_cleared else 0)
        note = ""
        if isinstance(unit, Servant) and (fall := self._servant_fall(unit)):
            note = f" ({fall})"
        result.log.append(f"[Drain] {unit.name}: {drain:,} HP{note}, HP {unit.hp:,}")
        self._fall_triggers(result.log)

    def _end_turn(self, result: TurnResult) -> None:
        self._enemy_phase = False
        if self._tick_buffs(() if result.wave_cleared else self.enemies, result.log):
            self._process_breaks(result.log)
            self._clear_corpses(result.log)
            result.wave_cleared = result.wave_cleared or not any(e.alive for e in self.enemies) and any(
                s.alive for s in (*self.party, *self.reserve))
        result.stars_gained += self._trigger_stars
        self._trigger_stars = 0
        result.stars_gained = min(max(result.stars_gained, 0), F.MAX_STARS)
        self.stars = result.stars_gained
        self.turn += 1

        if result.wave_cleared:
            result.log.append(f"[Wave] {self.wave_idx + 1}/{len(self.waves)} cleared")
        # The last wave counts as won even if a sacrifice NP cleared it with nobody left standing.
        if result.wave_cleared and self.wave_idx + 1 == len(self.waves):
            self.state = "win"
        elif not any(s.alive for s in (*self.party, *self.reserve)):
            self.state = "lose"
        elif result.wave_cleared:
            self.wave_idx += 1
            self.target_idx = 0
        result.state = self.state
        if self.state == "ongoing":
            self._fill_front(result.log)
            self._sync_field()
            self._deal_hand()

    def _tick_buffs(self, turn_of: Sequence[Combatant], log: list[str]) -> bool:
        """Half a turn passes: the turn of the side `turn_of` is over. Tells whether that triggered anything.

        Turn-end and delayed effects come after the countdown, so what they give keeps its full length.
        """
        due = []
        for side in (self.party, self.enemies):
            for unit in side:
                for b in unit.buffs:
                    if b.sub_effects and unit.alive and (b.effect_type is E.TRIGGER_TURN_END and side is turn_of
                                                         or b.effect_type is E.TRIGGER_DELAYED and b.turns == 0.5):
                        due.append((unit, b))
                unit.tick_buffs()
        self._sync_field()
        for unit, b in due:
            if unit.alive:
                self._fire(unit, [b], log)
        return bool(due)

    def _fill_front(self, log: list[str]) -> None:
        """Dead front servants are replaced from the head of the reserve when the next turn starts."""
        for i, s in enumerate(self.party):
            if not s.alive and self.reserve:
                self.party[i] = self.reserve.pop(0)
                self._inherit_cards(i)
                self._unlock_hand()
                log.append(f"[Party] {self.party[i].name} enters for {s.name}")

    def _inherit_cards(self, slot: int) -> None:
        deck = self.party[slot].deck
        self.hand, self._deck = (
            [replace(c, card_type=deck[c.deck_idx]) if c.servant_idx == slot else c for c in cards]
            for cards in (self.hand, self._deck))

    def _deal_hand(self) -> None:
        members = [i for i, s in enumerate(self.party) if s.alive]
        if self.hand and members == self._deck_members and any(self.party[i].has(E.CARD_LOCK) for i in members):
            self.hand = [replace(c, card_type=self.party[c.servant_idx].deck[c.deck_idx], stars=0) for c in self.hand]
        else:
            self._unlock_hand()
            if not self._deck or members != self._deck_members:
                cards = [CommandCard(i, c, deck_idx=k) for i in members for k, c in enumerate(self.party[i].deck)]
                self._deck = [cards[k] for k in self.rng.permutation(len(cards))]
                self._deck_members = members
            blocked = {i for i in members if self.party[i].consume(E.NO_CARDS)}
            if blocked:  # to the bottom of the deck, so with everybody blocked nothing changes
                self._deck.sort(key=lambda c: c.servant_idx in blocked)
            self.hand, self._deck = self._deck[:HAND_SIZE], self._deck[HAND_SIZE:]
        self._retype_hand()
        self._star_bonus = F.star_weights([0] * len(self.hand), self.rng)
        self._give_stars(self.stars)
        self.stars = 0

    def _shuffle_cards(self) -> None:
        """All cards go back into the deck, also the ones played on earlier turns, and a new hand is dealt."""
        self.stars = self._held_stars()
        self._unlock_hand()
        self._deck = []
        self._deal_hand()

    def _unlock_hand(self) -> None:
        for s in (*self.party, *self.reserve):
            if s.has(E.CARD_LOCK):
                s.buffs = [b for b in s.buffs if b.effect_type is not E.CARD_LOCK]

    def _retype_hand(self) -> None:
        """Show card type changes on the dealt cards. The deck keeps the real types for when the buff is over."""
        for i, s in enumerate(self.party):
            if change := next((b.card for b in reversed(s.buffs) if b.effect_type is E.CARD_CHANGE), None):
                self.hand = [replace(c, card_type=change) if c.servant_idx == i else c for c in self.hand]

    def _reshare_stars(self) -> None:
        """Stars are only fixed when attacking in game, so a changed star weight moves the dealt ones."""
        self._take_stars(0)

    def _held_stars(self) -> int:
        return sum(c.stars for c in self.hand)

    def _take_stars(self, stars: int) -> None:
        left = max(self._held_stars() - stars, 0)
        self.hand = [replace(c, stars=0) for c in self.hand]
        self._give_stars(left)

    def _give_stars(self, stars: int) -> None:
        if not stars:
            return
        weights = [self.party[c.servant_idx].star_pull(c.card_type) + b for c, b in zip(self.hand, self._star_bonus)]
        held = F.distribute_stars(stars, weights, self.rng, [c.stars for c in self.hand])
        self.hand = [replace(c, stars=s) for c, s in zip(self.hand, held)]

    # ---------- helpers ----------

    def _require_ongoing(self) -> None:
        if self.state != "ongoing":
            raise ValueError(f"battle is over ({self.state})")

    def _ready_master_skills(self) -> list[int]:
        return [k for k, cd in enumerate(self.master_cooldowns) if cd == 0] if self.state == "ongoing" else []

    def _order_change_skill(self) -> int | None:
        skills = self.mystic_code.skills if self.mystic_code else ()
        return next((k for k, s in enumerate(skills) if any(e.effect_type is E.ORDER_CHANGE for e in s.effects)), None)

    @staticmethod
    def _needs_ally(skill: Skill) -> bool:
        return any(e.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for e in skill.effects)

    def _run_skill(
        self, skill: Skill, actor_idx: int | None, ally_idx: int | None, who: str, choice: int | None = None,
    ) -> list[str]:
        if self._needs_ally(skill) and (
                ally_idx is None or not 0 <= ally_idx < len(self.party) or not self.party[ally_idx].alive):
            raise ValueError(f"{skill.name} needs a living ally target")
        log = [f"[Skill] {who}: {skill.name}"]
        stars = self._apply_effects(
            skill.effects, None if actor_idx is None else self.party[actor_idx], self.party, self.enemies,
            None if ally_idx is None else self.party[ally_idx], self.enemies[self.target_idx], log, choice=choice)
        self._process_breaks(log)
        self._clear_corpses(log)
        stars += self._trigger_stars
        self._trigger_stars = 0
        if any(e.effect_type is E.CARD_CHANGE for e in skill.effects):
            self._retype_hand()
        if any(e.effect_type in (E.STAR_WEIGHT_UP, E.CARD_CHANGE) for e in skill.effects):
            self._reshare_stars()
        if stars > 0:
            self._give_stars(stars)
        elif stars < 0:
            self._take_stars(-stars)
        self._pending_log += log
        return log

    def _retarget(self) -> None:
        if not self.enemies[self.target_idx].alive:
            self.target_idx = next((i for i, e in enumerate(self.enemies) if e.alive), self.target_idx)

    @staticmethod
    def _add_np(servant: Servant, amount: float) -> float:
        before = servant.np
        servant.np = min(max(round(before + amount, 2), 0.0), servant.max_np)
        if amount > 0 and servant.np >= F.NP_ROUND_UP:
            servant.np = max(servant.np, F.FULL_NP)
        return servant.np - before

    def _apply_effects(
        self, effects: Sequence[Effect], actor: Combatant | None, allies: Sequence[Combatant],
        foes: Sequence[Combatant], ally: Combatant | None, foe: Combatant, log: list[str],
        outcomes: list[tuple[list[Combatant], list[int]]] | None = None, repeat: bool = False, choice: int | None = None,
    ) -> int:
        """Apply skill / NP effects and return the stars they generate, minus the ones they take.

        `outcomes` holds, for every effect, its targets and the ids of those it worked on. `repeat`: these effects ran
        before in the same attack, so the ones marked `once` are passed over and keep the outcome in `outcomes`.
        `choice`: the option of a skill that has some, None = _default_choice.
        """
        stars, roll = 0, None
        if choice is None and any(e.choice is not None for e in effects):
            choice = self._default_choice(effects, foe, self._held_stars() if allies is self.party else 0)
        outcomes = [] if outcomes is None else outcomes
        outcomes += [([], []) for _ in range(len(effects) - len(outcomes))]
        for i, e in enumerate(effects):
            if repeat and e.once:
                continue
            outcomes[i] = [], (worked := [])  # nobody so far, which also counts as a failure
            if e.choice is not None and e.choice != choice:
                continue
            if e.roll:
                roll = self.rng.random() if roll is None else roll
                if not e.roll[0] <= roll < e.roll[1]:
                    continue
            if e.min_stars or e.max_stars is not None:
                held = self._held_stars() + stars
                if held < e.min_stars or (e.max_stars is not None and held > e.max_stars):
                    log.append(f"    {e.effect_type.value} needs {'at least' if held < e.min_stars else 'at most'} "
                               f"{e.min_stars if held < e.min_stars else e.max_stars} stars")
                    continue
            if e.after_func and e.after_who != "same" and not self._after_fits(e, outcomes):
                log.append(f"    {e.effect_type.value} needs effect {abs(e.after_func)} to {'work' if e.after_func > 0 else 'fail'}")
                continue
            if not self._field_fits(e):
                log.append(f"    {e.effect_type.value} needs field {'/'.join(e.needs_field)}")
                continue
            if e.effect_type is E.CARD_SHUFFLE:  # about the deck, not a unit
                if allies is self.party and not self._enemy_phase:
                    self._shuffle_cards()
                    worked.append(id(actor))
                    log.append(f"    {e.effect_type.value}")
                continue
            aimed = self._effect_targets(e.target, actor, allies, foes, ally, foe)
            if e.pick:
                aimed = self._pick([u for u in aimed if e.reaches(u)], e.pick)
            outcomes[i] = aimed, worked
            targets = [u for u in aimed if e.reaches(u)]
            if e.after_func and e.after_who == "same":
                before = outcomes[abs(e.after_func) - 1][1]
                targets = [u for u in targets if (id(u) in before) == (e.after_func > 0)]
            if e.effect_type in (E.STAR_GAIN, E.STAR_LOSS):
                if (targets or not e.needs) and self.rng.random() < e.probability:
                    gain = e.effect_type is E.STAR_GAIN
                    stars += int(e.value) if gain else -int(e.value)
                    worked += map(id, targets)
                    log.append(f"    {e.effect_type.value} {'+' if gain else '-'}{e.value}")
                continue
            for unit in targets:
                rate, value = e.probability, e.value
                if e.effect_type is E.INSTANT_DEATH:
                    if (isinstance(unit, Enemy) and unit.break_bars_remaining > 0) or unit.consume(E.DEATH_IMMUNE):
                        log.append(f"    {e.effect_type.value} blocked by {unit.name}")
                        continue
                    chance = actor.total(E.DEATH_CHANCE, foe=unit) if actor else 0.0
                    rate *= unit.death_rate * (1 + chance - unit.total(E.DEATH_RESIST))
                # A chance above 100% overcomes that much resistance
                if e.effect_type is E.BUFF_CLEAR and (resist := unit.total(E.BUFF_REMOVAL_RESIST)) and (
                        self._removable(e, unit) and self.rng.random() < round(resist - max(rate - 1, 0), 6)):
                    unit.consume(E.BUFF_REMOVAL_RESIST)
                    log.append(f"    {e.effect_type.value} blocked by {unit.name}")
                    continue
                if e.effect_type not in INSTANT:
                    immunity, resist, chance = (E.DEBUFF_IMMUNE, E.DEBUFF_RESIST, E.DEBUFF_CHANCE) if is_debuff(e) else (
                        E.BUFF_BLOCK, E.BUFF_RESIST, E.BUFF_CHANCE)
                    incoming = incoming_traits(e.effect_type, e.states)
                    if unit.consume_immunity(immunity, incoming, actor):
                        log.append(f"    {e.effect_type.value} blocked by {unit.name}")
                        continue
                    rate += (actor.rate_for(chance, incoming, unit) if actor else 0.0) - unit.rate_for(resist, incoming, actor)
                if self.rng.random() >= round(rate, 6):
                    log.append(f"    {e.effect_type.value} missed {unit.name}")
                    continue
                if e.effect_type is E.CHECK:
                    worked.append(id(unit))
                    continue
                if e.effect_type is E.NP_CHARGE and e.per_state:
                    count = self._count_among(e, unit, allies, foes)
                    if not count:
                        log.append(f"    {e.effect_type.value} missed {unit.name}")
                        continue
                    value *= count
                if e.effect_type in (E.NP_ABSORB, E.HP_ABSORB, E.CHARGE_ABSORB):
                    givers = [u for t in e.among for u in self._effect_targets(t, actor, allies, foes, ally, foe)]
                    if not (value := self._absorb(e, unit, givers)):
                        log.append(f"    {e.effect_type.value} missed {unit.name}")
                        continue
                elif e.effect_type is E.NP_MULTIPLY:
                    if isinstance(unit, Servant):
                        self._add_np(unit, unit.np * value)
                elif e.effect_type is E.EXTEND_BUFFS:
                    if not (longer := [b for b in unit.buffs if b.turns > 0 and not b.passive
                                       and not b.traits.isdisjoint(e.removes)]):
                        continue
                    for b in longer:
                        b.turns += e.value
                elif e.effect_type in (E.NP_CHARGE, E.NP_LOSS):
                    if isinstance(unit, Servant):
                        self._add_np(unit, value if e.effect_type is E.NP_CHARGE else -value)
                elif e.effect_type is E.HEAL:
                    unit.heal(e.value * (1 + actor.total(E.HEAL_GIVEN_UP)) if actor else e.value)
                elif e.effect_type in (E.HP_LOSS, E.HP_LOSS_LETHAL):
                    unit.hp = max(unit.hp - int(e.value), 1 if e.effect_type is E.HP_LOSS else 0)
                elif e.effect_type is E.COOLDOWN_DOWN:
                    if isinstance(unit, Servant):
                        delta = int(e.value)
                        unit.cooldowns = [max(cd - delta, 0) if cd > 0 else 0 for cd in unit.cooldowns]
                elif e.effect_type is E.STATE_MOVE:
                    self._move_states(e, unit, allies, foes)
                elif e.effect_type in (E.DEBUFF_CLEAR, E.BUFF_CLEAR, E.STATE_CLEAR):
                    gone = {id(b) for b in self._removable(e, unit)}
                    cleared = bool(gone)
                    unit.buffs = [b for b in unit.buffs if id(b) not in gone]
                    unit.hp = min(unit.hp, unit.effective_max_hp)
                    if isinstance(unit, Servant):
                        unit.sync_np()
                elif e.effect_type is E.CHARGE_DOWN:
                    if isinstance(unit, Enemy):  # a negative value fills the gauge
                        unit.charge = min(max(unit.charge - int(e.value), 0), max(unit.charge_max, unit.charge))
                elif e.stack_limit and e.stack_limit <= sum(
                        (b.effect_type, b.grants) == (e.effect_type, e.grants) for b in unit.buffs):
                    continue
                elif e.effect_type not in (E.INSTANT_DEATH, E.FORCE_DEATH):
                    own_turn = actor is None or (allies is self.enemies) == self._enemy_phase
                    unit.buffs.append(_buff(_converted(e, unit), self._buff_turns(e, own_turn)))
                    if e.effect_type is E.MAX_HP_UP:
                        if e.value > 0:
                            unit.hp = min(unit.hp + int(e.value), unit.effective_max_hp)
                        else:
                            unit.hp = min(unit.hp, unit.effective_max_hp)
                    elif e.effect_type is E.NP_CHANGE and isinstance(unit, Servant):
                        unit.sync_np()
                if e.effect_type not in (E.DEBUFF_CLEAR, E.BUFF_CLEAR, E.STATE_CLEAR) or cleared:
                    worked.append(id(unit))
                if self.enable_logging:
                    about = e.versus or e.removes or e.grants
                    versus = f"({'/'.join(about)})" if about else ""
                    card = f"[{e.card.value}]" if e.card else ""
                    log.append(f"    {e.effect_type.value}{card}{versus} {value or ''} -> {unit.name}")
                if e.effect_type in (E.INSTANT_DEATH, E.FORCE_DEATH):
                    unit.hp = 0
                # Enemies get their Guts in _clear_corpses
                if not unit.alive and isinstance(unit, Servant) and self._servant_fall(unit) == "GUTS":
                    log.append(f"    GUTS {unit.hp} -> {unit.name}")
            self._sync_field()
            self._fall_triggers(log)
        return stars

    def _absorb(self, e: Effect, unit: Combatant, givers: Sequence[Combatant]) -> float:
        """Take NP, HP or charge from `givers` and hand it to `unit`. Returns how much that was."""
        taken = 0
        for giver in givers:
            if e.effect_type is E.HP_ABSORB:
                loss = min(int(e.value), giver.hp - 1)
                giver.hp -= loss
            elif e.effect_type is E.NP_ABSORB:
                loss = -self._add_np(giver, -e.value) if isinstance(giver, Servant) else 0
            else:
                ticks = min(e.times or 0, giver.charge) if isinstance(giver, Enemy) else 0
                giver.charge -= ticks
                loss = ticks * e.value
            taken += loss
        if e.effect_type is E.HP_ABSORB:
            unit.heal(taken)
        elif isinstance(unit, Servant):
            self._add_np(unit, taken)
        return taken

    @staticmethod
    def _after_fits(e: Effect, outcomes: Sequence[tuple[list[Combatant], list[int]]]) -> bool:
        """Whether the earlier effect that `e` depends on worked, or failed, the way `e` needs it to."""
        aimed, worked = outcomes[abs(e.after_func) - 1]
        everywhere = bool(worked) and all(id(u) in worked for u in aimed)
        if e.after_func > 0:
            return everywhere if e.after_who == "all" else bool(worked)
        return not (worked if e.after_who == "all" else everywhere)

    @staticmethod
    def _removable(e: Effect, unit: Combatant) -> list[Buff]:
        """The buffs a *_CLEAR effect takes from the unit; never passives."""
        if e.effect_type is E.STATE_CLEAR:  # counters are used up from the oldest one on
            return [b for b in unit.buffs if not b.passive and not b.marks.isdisjoint(e.removes)][:e.times]
        debuffs = e.effect_type is E.DEBUFF_CLEAR
        found = [b for b in unit.buffs if not b.passive and is_debuff(b) == debuffs
                 and (not b.traits.isdisjoint(e.removes) if e.removes else NEUTRAL not in b.states)]
        return found[-e.times:] if e.times else found

    def _pick(self, units: list[Combatant], how: str) -> list[Combatant]:
        """The one unit that `Effect.pick` stands for, or nobody if there is none."""
        if not units:
            return []
        if how == "lowest_hp":  # the first of several with the same share
            return [min(units, key=lambda u: u.hp / u.effective_max_hp)]
        # Only random() is asked for, because the harness runs effects with dice that have nothing else
        return [units[int(self.rng.random() * len(units)) if how == "random" else {"first": 0, "last": -1}[how]]]

    def _among(self, e: Effect, unit: Combatant, allies: Sequence[Combatant], foes: Sequence[Combatant]) -> list[Combatant]:
        return [u for t in e.among for u in self._effect_targets(t, unit, allies, foes, unit, unit)]

    def _count_among(self, e: Effect, unit: Combatant, allies: Sequence[Combatant], foes: Sequence[Combatant]) -> int:
        """How often an NP charge with `per_state` counts for `unit`."""
        return sum(u.count_states(e.per_state, e.per_trait, passives=e.sees_passives) for u in self._among(e, unit, allies, foes))

    def _move_states(self, e: Effect, unit: Combatant, allies: Sequence[Combatant], foes: Sequence[Combatant]) -> None:
        for giver in self._among(e, unit, allies, foes):
            moved = [b for b in giver.buffs if not b.passive and not b.marks.isdisjoint(e.removes)]
            giver.buffs = [b for b in giver.buffs if not any(b is m for m in moved)]
            unit.buffs = unit.buffs + moved

    @staticmethod
    def _effect_targets(
        target: T, actor: Combatant | None, allies: Sequence[Combatant], foes: Sequence[Combatant],
        ally: Combatant | None, foe: Combatant,
    ) -> list[Combatant]:
        units = {
            T.SELF: lambda: [actor],
            T.ONE_ALLY: lambda: [ally],
            T.ALL_ALLIES: lambda: allies,
            T.OTHER_ALLIES: lambda: [u for u in allies if u is not actor],
            T.NOT_ONE_ALLY: lambda: [u for u in allies if u is not ally],
            T.ONE_ENEMY: lambda: [foe],
            T.ALL_ENEMIES: lambda: foes,
        }[target]()
        return [u for u in units if u.alive]
