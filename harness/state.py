"""Battle state: what the screen shows, plus what has to be tracked because it is not shown."""
from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, replace

import numpy as np

from . import battle_ocr
from .choices import resolve_choices
from .client import SCHEMA_VERSION, CardChain, MasterSkill, ServantSkill, wave_specs
from .config import ChoiceSkill, Config, EnemyConfig
from .locations import Locations
from .vision import DigitReader, EnemyGauge, Frame, mini_card_owner, read_enemy_gauge, read_mini_hand_colors

log = logging.getLogger("harness")

STUN_TEMPLATES = ("stun", "immobilized", "stun_buster", "stun_arts", "stun_quick")
CARD_TEMPLATES = (("buster", "B"), ("art", "A"), ("quick", "Q"))
PRESENT_SIMILARITY = 0.70
STAGE_SIMILARITY = 0.85
NP_FACE_SIMILARITY = 0.80
FACE_SIMILARITY = 0.50
MINI_FACE_SIMILARITY = 0.60  # with a clear lead. The owner's face scores at least 0.94 there, others at most 0.67
NEVER_READY = 99  # reported as the cooldown of master skills that must not be used


@dataclass
class HandCard:
    index: int
    card: str | None  # "B" | "A" | "Q"; None if stunned or unrecognised
    slot: int | None  # field slot of the owner
    affinity: int = 0  # 1 = weak, -1 = resist
    stunned: bool = False
    crit_pct: int | None = None


@dataclass
class Hand:
    cards: list[HandCard]
    np_ready: list[bool]

    @property
    def complete(self) -> bool:
        """The server cannot represent stunned or unidentified cards."""
        return all(c.card is not None and c.slot is not None for c in self.cards)


def skill_cooldowns(name: str) -> list[int] | None:
    """Max-level cooldowns from the simulator's data, or None if the servant is unknown there."""
    from advisor import _find_servant

    try:
        return [s.cooldown for s in _find_servant(name).skills]
    except ValueError:
        return None


def master_skill_cooldowns(key: str) -> list[int]:
    from simulator import MYSTIC_CODES

    return [s.cooldown for s in MYSTIC_CODES[key].skills] if key in MYSTIC_CODES else []


class _BestGuess:
    """Dice for the simulator that let an effect through if it is more likely to work than not."""

    @staticmethod
    def random() -> float:
        return 0.5


class BuffTracker:
    """Buffs from the skills we cast. The screen only shows them as icons, so the simulator's own rules decide who gets
    what: a BattleEngine holds the units, but never plays a turn.

    Not tracked: buffs that trigger other effects, and anything NPs and enemies do. Whether an effect with a chance to
    fail worked is a guess.
    """

    def __init__(self, cfg: Config) -> None:
        from advisor import _find_servant
        from simulator import MYSTIC_CODES, BattleEngine, load_preset

        party = []
        for name in cfg.party:
            try:
                party.append(_find_servant(name))
            except ValueError:  # its skills are unknown, but it can still receive buffs
                party.append(replace(load_preset("mash"), name=name, skills=(), passives=()))
        waves = [[self._enemy(e) for e in wave] for wave in cfg.waves]
        self.configured = [len(wave) for wave in waves]
        self.engine = BattleEngine(enable_logging=False)
        self.engine.reset(party, waves, seed=0, mystic_code=MYSTIC_CODES.get(cfg.mystic_code))
        self.engine.rng = _BestGuess()
        self.members = [*self.engine.party, *self.engine.reserve]  # by party index

    def enemies(self, wave: int) -> list:
        """Go to `wave` (0-based, the last configured one at most)."""
        self.engine.wave_idx = min(max(wave, 0), len(self.engine.waves) - 1)
        return self.engine.enemies

    def start_wave(self, wave: int) -> None:
        """Its configured enemies, without any buffs. The last wave can start again if the config lists too few."""
        enemies = self.enemies(wave)
        del enemies[self.configured[self.engine.wave_idx]:]
        for enemy in enemies:
            enemy.buffs.clear()

    def add_enemy(self, wave: int, enemy: EnemyConfig) -> None:
        self.enemies(wave).append(self._enemy(enemy))

    @staticmethod
    def _enemy(e: EnemyConfig):
        from simulator import Enemy

        return Enemy(name=e.name, class_name=e.class_name or "shielder", max_hp=e.max_hp, atk=0)

    def tick(self, front: list[int]) -> None:
        """One turn passes, our half and the enemy's. Buffs in the back line stand still."""
        for unit in (*(self.members[m] for m in front), *self.engine.enemies):
            unit.tick_buffs()
            unit.tick_buffs()

    def fell(self, member: int) -> None:
        self.members[member].buffs.clear()

    def skill(self, member: int | None, skill: int, choice: ChoiceSkill | None = None) -> tuple:
        """Effects of a servant's skill, or of a master skill if `member` is None."""
        from simulator import EffectType

        code = self.engine.mystic_code
        skills = self.members[member].skills if member is not None else code.skills if code else ()
        effects = skills[skill].effects if skill < len(skills) else ()
        if member is None:
            return effects
        nps = [self.members[member].own_np, *self.members[member].np_variants]
        cards = [np_.card_type.value for np_ in nps]
        pick = choice.option if choice else 0  # no dialog, no change
        if choice and choice.kind in ("np2", "np3") and len(set(cards)) == len(cards):  # the dialog shows them in this order
            card = {"np2": "AB", "np3": "QAB"}[choice.kind][choice.option]
            pick = cards.index(card) if card in cards else 0
        return tuple(replace(e, value=pick) if e.effect_type is EffectType.NP_CHANGE and pick < len(nps) else e
                     for e in effects)

    def apply(self, effects: tuple, front: list[int], user: int | None, ally: int | None, foes: list, target: int,
              stars: int) -> None:
        from simulator import CardType, CommandCard, TargetType

        if ally is None and any(e.target in (TargetType.ONE_ALLY, TargetType.NOT_ONE_ALLY) for e in effects):
            log.warning("A skill was cast without its target; its buffs are not tracked")
            return
        eng = self.engine
        eng.party = [self.members[m] for m in front]
        eng.reserve = [unit for m, unit in enumerate(self.members) if m not in front]
        eng.hand = [CommandCard(0, CardType.BUSTER, stars)]  # some effects need stars
        for unit in self.members:
            unit.hp = unit.effective_max_hp  # HP costs are not tracked
        eng._apply_effects(effects, None if user is None else self.members[user], list(eng.party), foes,
                           None if ally is None else self.members[ally], foes[target], [])

    def attack(self, member: int, card: str | None, crit: bool = False) -> None:
        """Use up "for N attacks" buffs. `card`: "B", "A", "Q" or "EX"; None = the NP."""
        from simulator import CardType, EffectType as E
        from simulator.models import CARD_BUFF

        unit = self.members[member]
        kinds = {E.ATK_UP, E.POWER_UP} | ({E.CRIT_DMG_UP} if crit else set())
        if card is None:
            np_ = unit.noble_phantasm
            unit.spend({E.OVERCHARGE_UP}, np_.card_type, [])
            if not np_.damage_mult:
                return
            kinds.add(E.NP_DMG_UP)
        card_type = np_.card_type if card is None else CardType(card)
        unit.spend(kinds | {CARD_BUFF[card_type]}, card_type, self.engine.enemies)

    @staticmethod
    def describe(unit) -> list[dict]:
        """The "buffs" of a request. The server works out passives itself and has no way to take triggers."""
        from advisor import buff_to_dict

        return [buff_to_dict(b) for b in unit.buffs if not b.passive and not b.sub_effects]


class BattleState:
    """Port of FGA's ServantTracker + StageTracker, extended with cooldown and enemy tracking."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.battle_id = str(uuid.uuid4())
        self.reader = DigitReader(cfg.digits_dir)
        n = len(cfg.party)
        self.turn = 0
        self.wave = -1  # 0-based once the first turn starts
        self.total_waves = len(cfg.waves)  # corrected by the wave counter on the screen
        self.wave_turn = 0
        self.target = 0
        self.field: list[int | None] = [i if i < n else None for i in range(3)]  # slot -> party index
        self.queue: list[int] = list(range(3, n))
        self.last_seen: list[int | None] = list(self.field)
        self.portraits: dict[int, np.ndarray] = {}
        self.icons: dict[int, list[np.ndarray]] = {}
        self.faces: dict[int, np.ndarray] = {}
        self.support: int | None = None
        self.cooldowns = {i: [0, 0, 0] for i in range(n)}
        self.max_cooldowns = {i: skill_cooldowns(name) for i, name in enumerate(cfg.party)}
        self.master_max = master_skill_cooldowns(cfg.mystic_code)
        self.master_cd = [0] * 3
        self.master_skills_disabled_for_battle = False
        self.hp: dict[int, int] = {}
        self.np: dict[int, float] = {}
        self.played: set[int] = set()  # members who were in the front line when a turn ended
        self.np_ready: list[bool] | None = None
        self.stars: int | None = None
        self.enemy_hp: list[int | None] = [None] * 3
        self.enemy_seen = [False] * 3
        self.enemy_alive = [True] * 3
        self.choices = resolve_choices(cfg)
        self.buffs = BuffTracker(cfg)
        self.refused: set[tuple[int, int]] = set()  # skills whose dialog could not be answered
        self.reads: dict[str, int | None] = {}  # last OCR result per region, for the debug recorder
        self.gauges = [EnemyGauge()] * 3  # by screen slot
        self._reset_gauges()
        self._stage: np.ndarray | None = None

    def _reset_gauges(self) -> None:
        self.extra_enemies: list[EnemyConfig] = []  # on the screen, but not in the config
        self.enemy_slots = [0, 1, 2]  # index in `wave_enemies` -> screen slot
        self._slots_known = False
        self.enemy_breaks: list[int | None] = [None] * 3
        self.enemy_charge: list[tuple[int, int]] = [(0, 0)] * 3  # (last known charge, wave turn it was read)
        self.enemy_charge_max: list[int | None] = [None] * 3

    # -- turn / wave ---------------------------------------------------------------------------
    def begin_turn(self, frame: Frame, loc: Locations) -> None:
        if self.turn:
            self.played.update(m for m in self.field if m is not None)
        self.turn += 1
        self.wave_turn += 1
        self.np_ready = None
        counter = battle_ocr.read_wave_counter(frame, loc)
        self.reads["wave"] = counter and counter[0]
        if counter:
            wave, self.total_waves = counter[0] - 1, counter[1]
            if self.turn == 1 and counter[1] != len(self.cfg.waves):
                log.warning("The quest has %d wave(s) but the config lists %d", counter[1], len(self.cfg.waves))
        else:  # not readable, but it may still have changed
            same = self._stage is not None and frame.score(self._stage, loc.stage_count)[0] >= STAGE_SIMILARITY
            wave = self.wave if same else self.wave + 1
        if wave != self.wave:
            self.wave = wave
            self.wave_turn = 0
            self.target = 0
            self.enemy_hp, self.enemy_seen, self.enemy_alive = [None] * 3, [False] * 3, [True] * 3
            self._reset_gauges()
            self.buffs.start_wave(self.wave)
            self._stage = frame.crop(loc.stage_count)
            if self.wave >= len(self.cfg.waves):
                log.warning("Wave %d is not in the config; reusing the last configured wave", self.wave + 1)
        if self.turn > 1:
            self.buffs.tick([m for m in self.field if m is not None])
            if not self.master_skills_disabled_for_battle:
                self.master_cd = [max(c - 1, 0) for c in self.master_cd]
            for i in (p for p in self.field if p is not None):
                self.cooldowns[i] = [max(c - 1, 0) for c in self.cooldowns[i]]

    @property
    def configured_enemies(self) -> list[EnemyConfig]:
        return self.cfg.waves[min(max(self.wave, 0), len(self.cfg.waves) - 1)]

    @property
    def wave_enemies(self) -> list[EnemyConfig]:
        """The configured enemies of this wave, then those that only the screen shows."""
        return [*self.configured_enemies, *self.extra_enemies]

    # -- servants ------------------------------------------------------------------------------
    @property
    def alive(self) -> list[bool]:
        return [p is not None for p in self.field]

    def check_slot(self, slot: int, frame: Frame, loc: Locations) -> bool:
        """Update who stands in `slot`. Returns True if their face card still has to be captured."""
        if not frame.has("servant_exist", loc.servant_present(slot), PRESENT_SIMILARITY):
            # An empty slot means nobody is left in the back line.
            if self.field[slot] is not None:
                self.buffs.fell(self.field[slot])
            self.field[slot] = None
            self.queue.clear()
            return False
        member = self.field[slot]
        if member is None:
            return False
        is_support = not self.cfg.treat_support_like_own and frame.has(
            "servant_check_support", loc.servant_support_check(slot)
        )
        if member in self.portraits:
            if self.looks_unchanged(slot, frame, loc) and (self.support == member) == is_support:
                return False
            if not self.queue:
                log.warning("Slot %d shows an unexpected servant; keeping %s", slot + 1, self.cfg.party[member])
                return False
            self.buffs.fell(member)
            member = self.queue.pop(0)
            self.field[slot] = self.last_seen[slot] = member
            log.info("%s entered slot %d", self.cfg.party[member], slot + 1)
            if member in self.portraits:
                return member not in self.faces
        self._capture(member, slot, frame, loc)
        if is_support and self.support is None:
            self.support = member
        return member not in self.faces

    def looks_unchanged(self, slot: int, frame: Frame, loc: Locations) -> bool:
        """Whether the slot still shows the servant who was seen there."""
        portrait = self.portraits.get(self.field[slot])
        return portrait is not None and frame.score(portrait, loc.servant_change_check(slot))[0] >= 0.80

    def _capture(self, member: int, slot: int, frame: Frame, loc: Locations) -> None:
        self.portraits[member] = frame.crop(loc.servant_change_check(slot))
        # Servants enter with every skill ready, so this is the "ready" look of each icon.
        # After a transformation that is no longer true, so the first look is kept.
        self.icons.setdefault(member, [frame.crop(loc.skill_icon(slot, k)) for k in range(3)])

    @property
    def needs_capture(self) -> bool:
        return any(m is not None and m not in self.portraits for m in self.field)

    def transformed(self, slot: int) -> None:
        """The servant now looks different; without this they would be taken for someone else."""
        self.portraits.pop(self.field[slot], None)
        self.faces.pop(self.field[slot], None)

    def order_changed(self, front: int, back: int) -> None:
        out, into = self.field[front], self.queue[back]
        self.field[front] = self.last_seen[front] = into
        self.queue[back] = out

    # -- reading -------------------------------------------------------------------------------
    def _ocr(self, name: str, i: int, frame: Frame, top: int, value: int | None = None) -> int | None:
        """`value` is what `battle_ocr` has read. Without one, try the user's own region and digit samples."""
        regions = self.cfg.ocr.get(name)
        if value is None and regions:
            value = self.reader.read(name, frame.crop_full(regions[i]))
            value = value if value is not None and 0 <= value <= top else None
        self.reads[f"{name}{i}"] = value
        return value

    def _read_gauges(self, frame: Frame, loc: Locations, enemy_hp: list[int | None]) -> None:
        """Update breaks, charge and target from the screen; anything unclear keeps its previous estimate.

        `enemy_hp`: what was read in each screen slot.
        """
        if self.cfg.visual_gauges:
            self.gauges = [read_enemy_gauge(frame, loc, s) for s in range(3)]
        self._match_slots([s for s, g in enumerate(self.gauges) if g.present or enemy_hp[s] is not None], enemy_hp)
        if not self.cfg.visual_gauges:
            return
        enemies = self.wave_enemies
        for i, enemy in enumerate(enemies):
            gauge = self.gauges[self.enemy_slots[i]]
            if gauge.breaks is not None and gauge.breaks != self.enemy_breaks[i]:
                if self.enemy_breaks[i] is not None:
                    log.info("%s: %d break bar(s) left", enemy.name, gauge.breaks)
                self.enemy_breaks[i] = gauge.breaks
                self.enemy_hp[i] = None  # belongs to the previous bar
            # Fewer arrows than configured means that part of the gauge is hidden.
            # The configured number is only a guess for an enemy that is not in the config.
            guessed = i >= len(self.configured_enemies)
            if gauge.charge is not None and (guessed or gauge.charge_max >= enemy.charge_max):
                self.enemy_charge[i] = (gauge.charge, self.wave_turn)
                self.enemy_charge_max[i] = gauge.charge_max
        targeted = [i for i in range(len(enemies)) if self.gauges[self.enemy_slots[i]].targeted]
        if len(targeted) == 1:
            self.target = targeted[0]

    def _match_slots(self, present: list[int], enemy_hp: list[int | None]) -> None:
        """Find out which enemy is drawn in which slot, so that every living one on the screen has an entry."""
        if present and not self._slots_known:
            # A lone enemy is not always drawn in the first slot, so match the config from left to right.
            self._slots_known = True
            known = len(self.wave_enemies)
            if len(present) != known:
                log.warning("The screen shows %d enemies but the config lists %d", len(present), known)
            if len(present) >= known:
                self._use_slots(present[:known])
            elif not set(present) <= set(self.enemy_slots[:known]):
                empty = [s for s in (2, 1, 0) if s not in present]
                self._use_slots(sorted(present + empty[: known - len(present)]))
        for slot in present:
            if slot not in self.enemy_slots[: len(self.wave_enemies)] and enemy_hp[slot] != 0:
                self._add_enemy(slot, enemy_hp[slot])

    def _use_slots(self, slots: list[int]) -> None:
        self.enemy_slots = slots + [s for s in range(3) if s not in slots]

    def _add_enemy(self, slot: int, hp: int | None) -> None:
        """An entry for an enemy that the config does not list. Its class is a guess: that of the wave's first enemy."""
        like = self.configured_enemies[0]
        enemy = EnemyConfig(name=f"Enemy {slot + 1}", class_name=like.class_name or "berserker",
                            max_hp=hp or like.max_hp, charge_max=like.charge_max or 3)
        log.warning("The enemy in slot %d is not in the config; planning with HP %s, class %s", slot + 1,
                    f"{hp:,}" if hp else "unknown", enemy.class_name)
        self._use_slots([*self.enemy_slots[: len(self.wave_enemies)], slot])
        self.extra_enemies.append(enemy)
        self.buffs.add_enemy(self.wave, enemy)

    def read_battle(self, frame: Frame, loc: Locations) -> None:
        ally_hp, ally_np = battle_ocr.read_ally_hp(frame, loc), battle_ocr.read_ally_np(frame, loc)
        for slot, member in enumerate(self.field):
            if member is None:
                continue
            hp = self._ocr("party_hp", slot, frame, 1_000_000, ally_hp[slot])
            np_ = self._ocr("party_np", slot, frame, battle_ocr.MAX_NP, ally_np[slot])
            if hp is not None:
                self.hp[member] = hp
            if np_ is not None:
                self.np[member] = float(np_)
            else:
                self.np.pop(member, None)  # stale NP is worse than none
            for k, icon in enumerate(self.icons.get(member, [])):
                region = loc.skill_icon(slot, k)
                score = frame.score(icon, region)[0]
                cur = frame.crop(region)
                bright_ratio = float(cur.mean()) / max(float(icon.mean()), 1.0)
                ready = score >= 0.80 and bright_ratio >= 0.78
                ready = ready and (member, k) not in self.refused
                self.cooldowns[member][k] = 0 if ready else max(self.cooldowns[member][k], 1)
        self.stars = self._ocr("stars", 0, frame, battle_ocr.MAX_STARS, battle_ocr.read_crit_stars(frame, loc))

        by_slot = [self._ocr("enemy_hp", s, frame, 100_000_000, hp)
                   for s, hp in enumerate(battle_ocr.read_enemy_hp(frame, loc))]
        self._read_gauges(frame, loc, by_slot)
        reads = [by_slot[self.enemy_slots[i]] for i in range(len(self.wave_enemies))]
        known = len(self.configured_enemies)
        for i, hp in enumerate(reads[known:]):
            if hp and not self.enemy_seen[known + i]:  # the first look at its HP is the best guess of the maximum
                self.extra_enemies[i] = replace(self.extra_enemies[i], max_hp=hp)
        if any(r is not None for r in reads):  # otherwise the whole read failed; keep the last known values
            for i, hp in enumerate(reads):
                if hp is not None:
                    self.enemy_hp[i], self.enemy_seen[i], self.enemy_alive[i] = hp, True, hp > 0
                elif self.gauges[self.enemy_slots[i]].present:
                    pass  # only the number is hidden
                elif self.enemy_seen[i] or self.cfg.visual_gauges:
                    self.enemy_alive[i] = False  # the slot is empty while others can be read
        if not self.enemy_alive[self.target]:
            self.target = next((i for i in range(len(reads)) if self.enemy_alive[i]), 0)

    def read_hand(self, frame: Frame, loc: Locations) -> Hand:
        slots = {m: s for s, m in enumerate(self.field) if m is not None}
        support_cards = (
            {i for i in range(5) if frame.has("support", loc.card_support(i))} if self.support in slots else set()
        )
        # If no card shows the support label it may be hidden by buffs, so match the support by face too.
        candidates = {m: f for m, f in self.faces.items() if m in slots and not (support_cards and m == self.support)}
        cards = []
        for i in range(5):
            stunned = frame.has(STUN_TEMPLATES, loc.card_stun(i))
            kind = None if stunned else next((c for t, c in CARD_TEMPLATES if frame.has(t, loc.card_type(i))), None)
            if i in support_cards:
                owner = self.support
            else:
                scores = {m: frame.score(f, loc.card_face(i))[0] for m, f in candidates.items()}
                owner = max(scores, key=scores.get) if scores else None
                if owner is not None and scores[owner] < FACE_SIMILARITY:
                    owner = None
            region = loc.card_affinity(i)
            affinity = 0
            if kind:
                affinity = 1 if frame.has("weak", region) else -1 if frame.has("resist", region) else 0
            crit = self._ocr("crit", i, frame, 100) if "crit" in self.cfg.ocr else None
            if crit is not None and crit % 10:
                crit = None  # crit chance only comes in steps of 10
            cards.append(HandCard(i, kind, slots.get(owner), affinity, stunned, crit))
        self.np_ready = [
            m is not None and m in self.faces and frame.score(self.faces[m], loc.np_face(s))[0] >= NP_FACE_SIMILARITY
            for s, m in enumerate(self.field)
        ]
        return Hand(cards, self.np_ready)

    def read_mini_hand(self, frame: Frame, loc: Locations) -> Hand | None:
        """The hand from the small cards on the battle screen, or None if their colours are unclear.

        They do not show affinities and stuns as the card screen does. Call it after `read_battle`, which reads the NP.
        """
        colours = read_mini_hand_colors(frame, loc)
        if colours is None:
            return None
        slots = {m: s for s, m in enumerate(self.field) if m is not None}
        faces = {m: f for m, f in self.faces.items() if m in slots}
        support = self.support if self.support in slots else None
        owners = [mini_card_owner(frame, loc, i, faces, support, MINI_FACE_SIMILARITY) for i in range(5)]
        self.np_ready = [m is not None and self.np.get(m, 0.0) >= 100 for m in self.field]
        return Hand([HandCard(i, c, slots.get(m)) for i, (c, m) in enumerate(zip(colours, owners))], self.np_ready)

    # -- bookkeeping after taps ----------------------------------------------------------------
    def skill_used(self, slot: int, skill: int) -> None:
        member = self.field[slot]
        known = self.max_cooldowns[member]
        self.cooldowns[member][skill] = known[skill] if known and skill < len(known) else 5
        self.np_ready = None  # the skill may have changed NP

    def skill_refused(self, slot: int, skill: int) -> None:
        """The skill was cancelled; do not offer it again in this battle."""
        self.refused.add((self.field[slot], skill))

    def master_skill_used(self, skill: int) -> None:
        self.master_cd[skill] = self.master_max[skill] if skill < len(self.master_max) else 13
        self.np_ready = None

    def disable_master_skills(self) -> None:
        """For the rest of this battle. The server only leaves them alone if they are on cooldown."""
        self.master_skills_disabled_for_battle = True
        self.master_cd = [NEVER_READY] * 3

    def buffs_cast(self, action: ServantSkill | MasterSkill) -> None:
        """Record what a skill has put on everyone. Call it after the cast, before anything else changes."""
        user = self.field[action.servant] if isinstance(action, ServantSkill) else None
        if user is not None and (user, action.skill) in self.refused:
            return  # it was cancelled
        foes = self.buffs.enemies(self.wave)
        for foe, alive in zip(foes, self.enemy_alive):
            foe.hp = foe.effective_max_hp if alive else 0
        self.buffs.apply(
            self.buffs.skill(user, action.skill, self.choices.get((user, action.skill))),
            front=[m for m in self.field if m is not None],
            user=user,
            ally=None if action.target is None else self.field[action.target],
            foes=foes,
            target=self.target,
            stars=self.stars or 0,
        )

    def cards_played(self, chain: CardChain, hand: Hand) -> None:
        """Attacks use up buffs that only last for a number of them."""
        attackers = []
        for pick in chain.cards:
            card = None if pick.kind == "np" else hand.cards[pick.index]
            slot = pick.index if card is None else card.slot
            member = None if slot is None or card is not None and card.card is None else self.field[slot]
            attackers.append(member)
            if member is not None:
                self.buffs.attack(member, card and card.card, crit=card is not None and (card.crit_pct or 0) > 50)
        if attackers[0] is not None and len(set(attackers)) == 1:
            self.buffs.attack(attackers[0], "EX")

    # -- enemy estimates -----------------------------------------------------------------------
    def _charge(self, i: int) -> tuple[int, int]:
        """(charge, maximum). Gauges fill by one per enemy turn and empty after the NP."""
        top = self.enemy_charge_max[i] or self.wave_enemies[i].charge_max
        if top <= 0:
            return 0, top
        value, at = self.enemy_charge[i]
        return (value + self.wave_turn - at) % (top + 1), top

    def _bars(self, i: int) -> tuple[int, list[int]]:
        """(size of the current HP bar, remaining break bars). The config lists every bar of the enemy."""
        enemy, left = self.wave_enemies[i], self.enemy_breaks[i]
        bars = enemy.break_bars
        if left is None or left == len(bars):
            return enemy.max_hp, list(bars)
        if left > len(bars):  # the config is incomplete; the count still matters to the server
            return enemy.max_hp, list(bars) + [enemy.max_hp] * (left - len(bars))
        broken = len(bars) - left
        return bars[broken - 1], bars[broken:]

    def snapshot(self) -> dict:
        """What was recognised, for the debug recorder."""
        return {
            "field": [None if m is None else self.cfg.party[m] for m in self.field],
            "cooldowns": [None if m is None else list(self.cooldowns[m]) for m in self.field],
            "ocr": dict(self.reads),
            "enemy_slots": self.enemy_slots[: len(self.wave_enemies)],
            "enemy_gauges": [asdict(g) for g in self.gauges],
            "target": self.target,
        }

    # -- request -------------------------------------------------------------------------------
    def _member(self, member: int, slot: int) -> dict:
        cfg = self.cfg
        out = {
            "slot": slot,
            "name": cfg.party[member],
            "np_level": cfg.np_levels[member],
            "np": self.np.get(member, 0.0),
            "cooldowns": list(self.cooldowns[member]),
            "buffs": self.buffs.describe(self.buffs.members[member]),
        }
        if cfg.append2:
            out["append2"] = cfg.append2[member]
        if cfg.append5:
            out["append5"] = cfg.append5[member]
        if cfg.ces and cfg.ces[member]:
            out["ce"] = cfg.ces[member]
        if (out.get("append2") or out.get("ce")) and member not in self.np and member not in self.played:
            del out["np"]  # still the starting NP, which the server works out from Append 2 and the CE
        if member in self.hp:
            out["hp"] = self.hp[member]
        return out

    def request(self, hand: Hand | None = None, cards_only: bool = False) -> dict:
        party = []
        for slot, member in enumerate(self.field):
            if member is not None:
                entry = {**self._member(member, slot), "alive": True}
                if self.np_ready and self.np_ready[slot]:
                    entry["np"] = max(entry.get("np", 0.0), 100.0)
                party.append(entry)
            elif self.last_seen[slot] is not None:  # keep the slot so that indices still line up
                party.append({**self._member(self.last_seen[slot], slot), "alive": False, "hp": 0, "np": 0.0})
        enemies, tracked = [], self.buffs.enemies(self.wave)
        for i, e in enumerate(self.wave_enemies):
            alive = self.enemy_alive[i]
            bar, break_bars = self._bars(i)
            charge, charge_max = self._charge(i)
            hp = self.enemy_hp[i] if self.enemy_hp[i] is not None else bar
            enemies.append(
                {
                    "slot": i,
                    "name": e.name,
                    "class_name": e.class_name,
                    "alive": alive,
                    "hp": hp if alive else 0,
                    "max_hp": max(bar, hp),
                    "charge": charge,
                    "charge_max": charge_max,
                    "break_bars": break_bars,
                    "np_aoe": e.np_aoe,
                    "buffs": self.buffs.describe(tracked[i]) if alive else [],
                }
            )
        req = {
            "schema_version": SCHEMA_VERSION,
            "battle_id": self.battle_id,
            "mode": "turn_plan",
            "cards_only": cards_only,
            "turn": self.turn,
            "wave": min(self.wave + 1, len(self.cfg.waves)),
            "total_waves": len(self.cfg.waves),
            "stars": self.stars or 0,
            "target_idx": self.target,
            "mystic_code": self.cfg.mystic_code,
            "master_cooldowns": list(self.master_cd),
            "party": party,
            "reserve": [self._member(m, i) for i, m in enumerate(self.queue)],
            "enemies": enemies,
            "remaining_waves": wave_specs(self.cfg.waves[max(self.wave, 0) + 1 :]),
        }
        if self.cfg.quest:
            req["quest"] = self.cfg.quest
        if self.cfg.bridge.lookahead:
            req["lookahead"] = True
        if hand is not None and hand.complete:
            req["hand"] = [
                {"index": c.index, "servant_idx": c.slot, "card": c.card, "crit_pct": c.crit_pct or 0}
                for c in hand.cards
            ]
        return req

