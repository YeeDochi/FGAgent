from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces


CARD_TYPES = ("B", "A", "Q")
CARD_TO_IDX = {"B": 0, "A": 1, "Q": 2}
CARD_NAMES = {"B": "Buster", "A": "Arts", "Q": "Quick"}

# Action layout (Discrete 20):
#   0..8  : Servant (a // 3), Skill (a % 3)
#   9..13 : Command Card 0..4
#   14..16: Noble Phantasm of Servant 0..2
#   17..19: Set Target Enemy 0..2 (max 1 switch per turn)
NUM_SERVANTS = 3
NUM_SKILLS = 3
NUM_HAND_CARDS = 5
NUM_ENEMY_SLOTS = 3
NUM_ACTIONS = 20

MAX_WAVES = 3
MAX_TURNS = 25
REF_BOSS_HP = 45000.0
REF_SERVANT_ATK = 2000.0

SKILL_FEAT_DIM = 11
NP_FEAT_DIM = 6
ALLY_BASE_DIM = 10
ALLY_DIM = ALLY_BASE_DIM + NP_FEAT_DIM + NUM_SKILLS * (1 + SKILL_FEAT_DIM)  # 10 + 6 + 36 = 52
ENEMY_DIM = 9
HAND_CARD_DIM = 7
OBS_DIM = 8 + NUM_SERVANTS * ALLY_DIM + NUM_ENEMY_SLOTS * ENEMY_DIM + NUM_HAND_CARDS * HAND_CARD_DIM  # 226


@dataclass
class TimedBuff:
    value: float
    turns: int


@dataclass(frozen=True)
class SkillSpec:
    name: str
    max_cd: int
    atk_up: float = 0.0
    def_up: float = 0.0
    card_up: float = 0.0
    buff_turns: int = 3
    np_charge: float = 0.0
    heal: float = 0.0
    evade: bool = False
    taunt: bool = False
    def_down: float = 0.0
    stun: bool = False
    charge_drain: bool = False
    is_aoe_target: bool = False  # True = all allies (or all enemies for debuffs)

    def to_feature_vec(self) -> np.ndarray:
        return np.array(
            [
                np.clip(self.atk_up / 0.6, 0.0, 1.0),
                np.clip(self.def_up / 0.6, 0.0, 1.0),
                np.clip(self.card_up / 0.6, 0.0, 1.0),
                np.clip(self.np_charge / 100.0, 0.0, 1.0),
                np.clip(self.heal / 4000.0, 0.0, 1.0),
                1.0 if self.evade else 0.0,
                1.0 if self.taunt else 0.0,
                np.clip(self.def_down / 0.5, 0.0, 1.0),
                1.0 if self.stun else 0.0,
                1.0 if self.charge_drain else 0.0,
                1.0 if self.is_aoe_target else 0.0,
            ],
            dtype=np.float32,
        )


@dataclass(frozen=True)
class NPSpec:
    name: str
    kind: str  # "aoe_damage", "st_damage", "party_support", "aoe_debuff"
    color: str  # "B", "A", "Q"
    mult: float = 0.0
    heal: float = 0.0
    party_atk_up: float = 0.0
    party_def_up: float = 0.0
    party_np: float = 0.0
    party_evade: bool = False
    enemy_def_down: float = 0.0
    enemy_stun: bool = False
    enemy_charge_drain: bool = False

    def to_feature_vec(self) -> np.ndarray:
        color_val = 0.0 if self.color == "B" else (0.5 if self.color == "A" else 1.0)
        return np.array(
            [
                1.0 if self.kind == "aoe_damage" else 0.0,
                1.0 if self.kind == "st_damage" else 0.0,
                1.0 if self.kind == "party_support" else 0.0,
                np.clip(self.mult / 7.0, 0.0, 1.0),
                1.0 if (self.enemy_stun or self.enemy_charge_drain or self.enemy_def_down > 0) else 0.0,
                color_val,
            ],
            dtype=np.float32,
        )


@dataclass(frozen=True)
class ServantTemplate:
    name: str
    role: str
    max_hp: float
    atk: float
    deck: tuple[str, ...]
    np_spec: NPSpec
    skills: tuple[SkillSpec, SkillSpec, SkillSpec]


@dataclass
class Servant:
    template: ServantTemplate
    hp: float = 0.0
    np_gauge: float = 0.0
    skill_cds: list[int] = field(default_factory=lambda: [0, 0, 0])
    atk_buffs: list[TimedBuff] = field(default_factory=list)
    def_buffs: list[TimedBuff] = field(default_factory=list)
    card_buffs: list[TimedBuff] = field(default_factory=list)
    evade_turns: int = 0
    taunt_turns: int = 0

    def __post_init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.hp = self.template.max_hp
        self.np_gauge = 0.0
        self.skill_cds = [0, 0, 0]
        self.atk_buffs.clear()
        self.def_buffs.clear()
        self.card_buffs.clear()
        self.evade_turns = 0
        self.taunt_turns = 0

    @property
    def name(self) -> str:
        return self.template.name

    @property
    def max_hp(self) -> float:
        return self.template.max_hp

    @property
    def atk(self) -> float:
        return self.template.atk

    @property
    def deck(self) -> tuple[str, ...]:
        return self.template.deck

    @property
    def np_spec(self) -> NPSpec:
        return self.template.np_spec

    @property
    def skills(self) -> tuple[SkillSpec, SkillSpec, SkillSpec]:
        return self.template.skills

    @property
    def alive(self) -> bool:
        return self.hp > 0.0

    @property
    def atk_buff_total(self) -> float:
        return sum(b.value for b in self.atk_buffs)

    @property
    def def_buff_total(self) -> float:
        return sum(b.value for b in self.def_buffs)

    @property
    def card_buff_total(self) -> float:
        return sum(b.value for b in self.card_buffs)

    def add_np(self, amount: float) -> None:
        if self.alive:
            self.np_gauge = float(np.clip(self.np_gauge + amount, 0.0, 100.0))

    def heal(self, amount: float) -> None:
        if self.alive and amount > 0:
            self.hp = min(self.max_hp, self.hp + amount)

    def tick_end_of_turn(self) -> None:
        if not self.alive:
            return
        for i in range(NUM_SKILLS):
            if self.skill_cds[i] > 0:
                self.skill_cds[i] -= 1
        self.atk_buffs = [TimedBuff(b.value, b.turns - 1) for b in self.atk_buffs if b.turns > 1]
        self.def_buffs = [TimedBuff(b.value, b.turns - 1) for b in self.def_buffs if b.turns > 1]
        self.card_buffs = [TimedBuff(b.value, b.turns - 1) for b in self.card_buffs if b.turns > 1]
        if self.evade_turns > 0:
            self.evade_turns -= 1
        if self.taunt_turns > 0:
            self.taunt_turns -= 1


@dataclass
class Enemy:
    name: str
    tier: float  # 0.0=mob, 0.5=midboss, 1.0=boss
    max_hp: float
    atk: float
    max_charge: int
    np_mult: float
    np_aoe: bool
    stun_immune: bool = False

    hp: float = 0.0
    charge: int = 0
    def_debuffs: list[TimedBuff] = field(default_factory=list)
    stunned_turns: int = 0

    def __post_init__(self) -> None:
        self.hp = self.max_hp

    @property
    def alive(self) -> bool:
        return self.hp > 0.0

    @property
    def def_down_total(self) -> float:
        return sum(b.value for b in self.def_debuffs)

    def tick_end_of_turn(self) -> None:
        if not self.alive:
            return
        self.def_debuffs = [TimedBuff(b.value, b.turns - 1) for b in self.def_debuffs if b.turns > 1]
        if self.stunned_turns > 0:
            self.stunned_turns -= 1


@dataclass
class CommandCard:
    servant_idx: int
    card_type: str  # "B", "A", "Q"
    is_np: bool = False


def build_servant_pool() -> list[ServantTemplate]:
    """8 diverse FGO-inspired servant templates for random-party generalization."""
    return [
        ServantTemplate(
            name="아르토리아",
            role="AoE Buster DPS",
            max_hp=12000.0,
            atk=1450.0,
            deck=("B", "B", "A", "A", "Q"),
            np_spec=NPSpec(name="엑스칼리버(전체)", kind="aoe_damage", color="B", mult=3.6, party_np=10.0),
            skills=(
                SkillSpec("카리스마(전체공+25%)", max_cd=5, atk_up=0.25, buff_turns=3, is_aoe_target=True),
                SkillSpec("마력방출(카드+45%/1T)", max_cd=5, card_up=0.45, buff_turns=1),
                SkillSpec("빛의여정(NP+50%)", max_cd=6, np_charge=50.0),
            ),
        ),
        ServantTemplate(
            name="에미야",
            role="AoE Balanced DPS",
            max_hp=11800.0,
            atk=1300.0,
            deck=("B", "A", "A", "A", "Q"),
            np_spec=NPSpec(name="무한의검제(전체)", kind="aoe_damage", color="B", mult=3.3),
            skills=(
                SkillSpec("심안(회피1T+방+20%)", max_cd=6, evade=True, def_up=0.20, buff_turns=3),
                SkillSpec("투영마술(카드+35%+NP30%)", max_cd=5, card_up=0.35, buff_turns=2, np_charge=30.0),
                SkillSpec("천리안(적전체방깎25%)", max_cd=5, def_down=0.25, buff_turns=3, is_aoe_target=True),
            ),
        ),
        ServantTemplate(
            name="쿠훌린",
            role="ST Survivor DPS",
            max_hp=12200.0,
            atk=1250.0,
            deck=("B", "B", "A", "Q", "Q"),
            np_spec=NPSpec(name="게볼그(단일)", kind="st_damage", color="Q", mult=5.8),
            skills=(
                SkillSpec("화살막이(회피1T+방+20%)", max_cd=5, evade=True, def_up=0.20, buff_turns=3),
                SkillSpec("전투속행(회복2500+NP30%)", max_cd=5, heal=2500.0, np_charge=30.0),
                SkillSpec("룬마술(공+35%/3T)", max_cd=5, atk_up=0.35, buff_turns=3),
            ),
        ),
        ServantTemplate(
            name="헤라클레스",
            role="ST Glass Cannon",
            max_hp=9800.0,
            atk=1750.0,
            deck=("B", "B", "B", "A", "Q"),
            np_spec=NPSpec(name="나인라이브즈(단일)", kind="st_damage", color="B", mult=5.4, enemy_def_down=0.20),
            skills=(
                SkillSpec("용맹(공+45%/3T)", max_cd=5, atk_up=0.45, buff_turns=3),
                SkillSpec("심안(회피1T+회복1500)", max_cd=6, evade=True, heal=1500.0),
                SkillSpec("광화폭주(카드+30%+NP30%)", max_cd=6, card_up=0.30, buff_turns=2, np_charge=30.0),
            ),
        ),
        ServantTemplate(
            name="제갈공명",
            role="NP & Disrupt Support",
            max_hp=13800.0,
            atk=900.0,
            deck=("B", "A", "A", "A", "Q"),
            np_spec=NPSpec(
                name="석병팔진(전체방깎+차지감소+스턴)",
                kind="aoe_debuff",
                color="A",
                mult=0.0,
                enemy_def_down=0.30,
                enemy_stun=True,
                enemy_charge_drain=True,
            ),
            skills=(
                SkillSpec("감식안(전체NP+30%)", max_cd=6, np_charge=30.0, is_aoe_target=True),
                SkillSpec("충언(전체방+30%+NP15%)", max_cd=6, def_up=0.30, buff_turns=3, np_charge=15.0, is_aoe_target=True),
                SkillSpec("지휘(전체공+30%+NP15%)", max_cd=6, atk_up=0.30, buff_turns=3, np_charge=15.0, is_aoe_target=True),
            ),
        ),
        ServantTemplate(
            name="캐밥",
            role="Arts & Defense Support",
            max_hp=14000.0,
            atk=920.0,
            deck=("B", "A", "A", "A", "Q"),
            np_spec=NPSpec(
                name="라운드오브아발론(전체공+회복+회피)",
                kind="party_support",
                color="A",
                heal=2200.0,
                party_atk_up=0.30,
                party_evade=True,
            ),
            skills=(
                SkillSpec("희망의카리스마(전체공+20%+NP30%)", max_cd=5, atk_up=0.20, buff_turns=3, np_charge=30.0, is_aoe_target=True),
                SkillSpec("호수의가호(전체방+25%+NP20%)", max_cd=5, def_up=0.25, buff_turns=3, np_charge=20.0, is_aoe_target=True),
                SkillSpec("선정의검(전체카드+30%+회피)", max_cd=7, card_up=0.30, buff_turns=2, evade=True, is_aoe_target=True),
            ),
        ),
        ServantTemplate(
            name="마슈",
            role="Tank Support",
            max_hp=15200.0,
            atk=950.0,
            deck=("B", "B", "A", "A", "Q"),
            np_spec=NPSpec(
                name="로드카멜롯(전체방+공+회복)",
                kind="party_support",
                color="A",
                heal=2000.0,
                party_atk_up=0.25,
                party_def_up=0.35,
            ),
            skills=(
                SkillSpec("눈보라의벽(전체방+35%/3T)", max_cd=5, def_up=0.35, buff_turns=3, is_aoe_target=True),
                SkillSpec("때로는덧없이(자가회피+NP25%)", max_cd=6, evade=True, np_charge=25.0),
                SkillSpec("분발의방패(도발1T+NP30%)", max_cd=5, taunt=True, def_up=0.30, buff_turns=1, np_charge=30.0),
            ),
        ),
        ServantTemplate(
            name="우시와카마루",
            role="ST Quick & Disrupt DPS",
            max_hp=11500.0,
            atk=1350.0,
            deck=("B", "A", "A", "Q", "Q"),
            np_spec=NPSpec(name="단노우라(단일)", kind="st_damage", color="Q", mult=5.7),
            skills=(
                SkillSpec("천구의병법(전체공+20%+NP20%)", max_cd=5, atk_up=0.20, buff_turns=3, np_charge=20.0, is_aoe_target=True),
                SkillSpec("연비의조약(회피1T+카드+30%)", max_cd=6, evade=True, card_up=0.30, buff_turns=2),
                SkillSpec("기습(적단일차지감소+방깎25%)", max_cd=5, charge_drain=True, def_down=0.25, buff_turns=3),
            ),
        ),
    ]


class FGOCombatEnv(gym.Env):
    """Variable-wave FGO combat simulator with:
      - Data-driven Skill/NP effect featurization (226-dim normalized obs)
      - Random 3-servant party sampled from an 8-servant pool every episode
      - Manual enemy targeting (actions 17..19) + action masking for MaskablePPO
      - Distinct enemy disruption mechanics (Def Down / Stun with immunity / Charge Drain)
    """

    metadata = {"render_modes": ["ansi"]}

    def __init__(
        self,
        max_turns: int = MAX_TURNS,
        enable_logging: bool = False,
        fixed_total_waves: int | None = None,
        fixed_party_indices: tuple[int, int, int] | None = None,
    ) -> None:
        super().__init__()
        self.max_turns = max_turns
        self.enable_logging = enable_logging
        self.fixed_total_waves = fixed_total_waves
        self.fixed_party_indices = fixed_party_indices

        self.servant_pool: list[ServantTemplate] = build_servant_pool()
        self.action_space = spaces.Discrete(NUM_ACTIONS)
        self.observation_space = spaces.Box(
            low=0.0, high=1.0, shape=(OBS_DIM,), dtype=np.float32
        )

        self.servants: list[Servant] = [Servant(self.servant_pool[i]) for i in range(NUM_SERVANTS)]
        self.waves: list[list[Enemy]] = []
        self.total_waves: int = 1
        self.current_wave_idx: int = 0
        self.target_enemy_idx: int = 0
        self.target_switched_this_turn: bool = False
        self.turn: int = 1
        self.hand: list[CommandCard] = []
        self.selected_actions: list[int] = []
        self.selected_cards: list[CommandCard] = []
        self.wave_initial_hp: float = 1.0
        self.battle_log: list[str] = []
        self.terminated: bool = False
        self.truncated: bool = False

    def _log(self, msg: str) -> None:
        if self.enable_logging:
            self.battle_log.append(msg)

    def _sample_party(self) -> list[Servant]:
        if self.fixed_party_indices is not None:
            idxs = self.fixed_party_indices
        else:
            idxs = self.np_random.choice(len(self.servant_pool), size=NUM_SERVANTS, replace=False)
        return [Servant(self.servant_pool[int(i)]) for i in idxs]

    def _make_enemy(self, kind: str, idx: int) -> Enemy:
        if kind == "mob":
            hp = float(self.np_random.integers(9000, 13001))
            atk = float(self.np_random.integers(1900, 2401))
            return Enemy(
                name=f"잡몹{idx + 1}",
                tier=0.0,
                max_hp=hp,
                atk=atk,
                max_charge=3,
                np_mult=2.5,
                np_aoe=False,
                stun_immune=False,
            )
        if kind == "midboss":
            hp = float(self.np_random.integers(23000, 30001))
            atk = float(self.np_random.integers(2600, 3101))
            return Enemy(
                name=f"중보스{idx + 1}",
                tier=0.5,
                max_hp=hp,
                atk=atk,
                max_charge=3,
                np_mult=2.8,
                np_aoe=False,
                stun_immune=bool(self.np_random.random() < 0.25),
            )
        # boss
        hp = float(self.np_random.integers(40000, 52001))
        atk = float(self.np_random.integers(3100, 3701))
        return Enemy(
            name="보스",
            tier=1.0,
            max_hp=hp,
            atk=atk,
            max_charge=3,
            np_mult=2.8,
            np_aoe=True,
            stun_immune=bool(self.np_random.random() < 0.45),
        )

    def _generate_waves(self) -> list[list[Enemy]]:
        if self.fixed_total_waves is not None:
            total = int(np.clip(self.fixed_total_waves, 1, MAX_WAVES))
        else:
            total = int(self.np_random.integers(1, MAX_WAVES + 1))

        waves: list[list[Enemy]] = []
        for w in range(total):
            is_final = w == total - 1
            enemies: list[Enemy] = []
            if is_final:
                enemies.append(self._make_enemy("boss", 0))
                extra_mobs = int(self.np_random.integers(0, 3))
                for i in range(extra_mobs):
                    enemies.append(self._make_enemy("mob", i))
            elif w == 0 and total == 3:
                num_mobs = int(self.np_random.integers(2, 4))
                for i in range(num_mobs):
                    enemies.append(self._make_enemy("mob", i))
            else:
                if self.np_random.random() < 0.65:
                    enemies.append(self._make_enemy("midboss", 0))
                    extra_mobs = int(self.np_random.integers(1, 3))
                    for i in range(extra_mobs):
                        enemies.append(self._make_enemy("mob", i))
                else:
                    num_mobs = int(self.np_random.integers(2, 4))
                    for i in range(num_mobs):
                        enemies.append(self._make_enemy("mob", i))
            waves.append(enemies)
        return waves

    @property
    def current_enemies(self) -> list[Enemy]:
        return self.waves[self.current_wave_idx]

    def _ensure_valid_target(self) -> Enemy | None:
        enemies = self.current_enemies
        if 0 <= self.target_enemy_idx < len(enemies) and enemies[self.target_enemy_idx].alive:
            return enemies[self.target_enemy_idx]
        for idx, e in enumerate(enemies):
            if e.alive:
                self.target_enemy_idx = idx
                return e
        return None

    def _deal_hand(self) -> None:
        pool: list[CommandCard] = []
        for s_idx, s in enumerate(self.servants):
            if s.alive:
                for c_type in s.deck:
                    pool.append(CommandCard(servant_idx=s_idx, card_type=c_type, is_np=False))

        if len(pool) <= NUM_HAND_CARDS:
            self.hand = pool
        else:
            chosen_indices = self.np_random.choice(len(pool), size=NUM_HAND_CARDS, replace=False)
            self.hand = [pool[int(i)] for i in chosen_indices]

        self.selected_actions = []
        self.selected_cards = []
        self.target_switched_this_turn = False
        self._ensure_valid_target()

    def reset(
        self,
        *,
        seed: int | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)

        self.servants = self._sample_party()
        self.waves = self._generate_waves()
        self.total_waves = len(self.waves)
        self.current_wave_idx = 0
        self.target_enemy_idx = 0
        self.turn = 1
        self.terminated = False
        self.truncated = False
        self.battle_log = []
        self.wave_initial_hp = max(1.0, sum(e.max_hp for e in self.current_enemies))

        self._deal_hand()
        party_str = ", ".join(f"{s.name}({s.template.role})" for s in self.servants)
        self._log(
            f"=== 전투 시작 (총 {self.total_waves} 웨이브) | 파티: [{party_str}] ==="
        )
        self._log(
            f"Wave 1/{self.total_waves}: "
            + ", ".join(
                f"{e.name}(HP {int(e.hp)}{', 스턴면역' if e.stun_immune else ''})"
                for e in self.current_enemies
            )
        )
        self._log_turn_header()

        return self._get_obs(), self._get_info()

    def _log_turn_header(self) -> None:
        if not self.enable_logging:
            return
        ally_str = " | ".join(
            f"{s.name} HP:{int(s.hp)}/{int(s.max_hp)} NP:{int(s.np_gauge)}%"
            if s.alive
            else f"{s.name}(사망)"
            for s in self.servants
        )
        enemy_str = " | ".join(
            f"{'*' if i == self.target_enemy_idx else ''}{e.name} HP:{int(e.hp)}/{int(e.max_hp)} CHG:{e.charge}/{e.max_charge}"
            f"{'[스턴]' if e.stunned_turns > 0 else ''}"
            for i, e in enumerate(self.current_enemies)
            if e.alive
        )
        hand_str = ", ".join(
            f"[{i}]{self.servants[c.servant_idx].name}-{c.card_type}" for i, c in enumerate(self.hand)
        )
        self._log(f"\n[Turn {self.turn} | Wave {self.current_wave_idx + 1}/{self.total_waves}]")
        self._log(f"  아군: {ally_str}")
        self._log(f"  적군: {enemy_str}")
        self._log(f"  배분 카드: {hand_str}")

    def action_masks(self) -> np.ndarray:
        """Boolean mask of valid actions for sb3-contrib MaskablePPO."""
        mask = np.zeros(NUM_ACTIONS, dtype=bool)
        if self.terminated or self.truncated:
            mask[9] = True
            return mask

        # Before 1st card: skills (0..8) and target switch (17..19)
        if len(self.selected_cards) == 0:
            for s_idx, s in enumerate(self.servants):
                if not s.alive:
                    continue
                for sk_idx in range(NUM_SKILLS):
                    if s.skill_cds[sk_idx] == 0:
                        mask[s_idx * NUM_SKILLS + sk_idx] = True

            if not self.target_switched_this_turn:
                for e_idx, e in enumerate(self.current_enemies):
                    if e.alive and e_idx != self.target_enemy_idx:
                        mask[17 + e_idx] = True

        # Command cards (9..13)
        for c_idx in range(len(self.hand)):
            act = 9 + c_idx
            if act not in self.selected_actions:
                mask[act] = True

        # Noble Phantasms (14..16)
        for s_idx, s in enumerate(self.servants):
            act = 14 + s_idx
            if s.alive and s.np_gauge >= 100.0 and act not in self.selected_actions:
                mask[act] = True

        return mask

    def _use_skill(self, s_idx: int, sk_idx: int) -> None:
        s = self.servants[s_idx]
        spec = s.skills[sk_idx]
        s.skill_cds[sk_idx] = spec.max_cd

        ally_targets = [a for a in self.servants if a.alive] if spec.is_aoe_target else [s]
        for ally in ally_targets:
            if spec.atk_up > 0:
                ally.atk_buffs.append(TimedBuff(spec.atk_up, spec.buff_turns))
            if spec.def_up > 0:
                ally.def_buffs.append(TimedBuff(spec.def_up, spec.buff_turns))
            if spec.card_up > 0:
                ally.card_buffs.append(TimedBuff(spec.card_up, spec.buff_turns))
            if spec.np_charge > 0:
                ally.add_np(spec.np_charge)
            if spec.heal > 0:
                ally.heal(spec.heal)
            if spec.evade:
                ally.evade_turns = max(ally.evade_turns, 1)
            if spec.taunt:
                ally.taunt_turns = max(ally.taunt_turns, 1)

        # Enemy debuffs / disruption
        if spec.def_down > 0 or spec.stun or spec.charge_drain:
            if spec.is_aoe_target:
                enemy_targets = [e for e in self.current_enemies if e.alive]
            else:
                tgt = self._ensure_valid_target()
                enemy_targets = [tgt] if tgt is not None else []
            for e in enemy_targets:
                if spec.def_down > 0:
                    e.def_debuffs.append(TimedBuff(spec.def_down, spec.buff_turns))
                if spec.stun and not e.stun_immune:
                    e.stunned_turns = max(e.stunned_turns, 1)
                if spec.charge_drain:
                    e.charge = max(0, e.charge - 1)

        self._log(f"  -> 스킬 사용: {s.name} - {spec.name}")

    def _resolve_turn(self) -> tuple[float, bool, bool]:
        reward = 0.0
        cards = self.selected_cards

        first_color = cards[0].card_type
        same_color = cards[0].card_type == cards[1].card_type == cards[2].card_type
        brave_chain = cards[0].servant_idx == cards[1].servant_idx == cards[2].servant_idx

        chain_tags: list[str] = []
        if same_color:
            chain_tags.append(f"{CARD_NAMES[first_color]} 체인")
        if brave_chain:
            chain_tags.append("브레이브 체인")

        card_desc = " -> ".join(
            f"{self.servants[c.servant_idx].name}({'보구' if c.is_np else c.card_type})"
            for c in cards
        )
        chain_str = f" [{' / '.join(chain_tags)}]" if chain_tags else ""
        self._log(f"  -> 카드 선택: {card_desc}{chain_str}")

        if same_color and first_color == "A":
            for s_idx in {c.servant_idx for c in cards}:
                self.servants[s_idx].add_np(20.0)

        pos_dmg_mult = (1.0, 1.2, 1.4)
        pos_np_mult = (1.0, 1.3, 1.6)
        total_dmg_dealt = 0.0
        kills_this_turn = 0

        for pos, card in enumerate(cards):
            if self._ensure_valid_target() is None:
                break

            attacker = self.servants[card.servant_idx]
            if not attacker.alive:
                continue

            atk_mult = 1.0 + attacker.atk_buff_total
            card_mult = 1.0 + attacker.card_buff_total
            if same_color and first_color == "B":
                atk_mult += 0.20

            if card.is_np:
                attacker.np_gauge = 0.0
                np_spec = attacker.np_spec

                if np_spec.kind == "party_support":
                    for ally in self.servants:
                        if not ally.alive:
                            continue
                        if np_spec.heal > 0:
                            ally.heal(np_spec.heal)
                        if np_spec.party_atk_up > 0:
                            ally.atk_buffs.append(TimedBuff(np_spec.party_atk_up, 3))
                        if np_spec.party_def_up > 0:
                            ally.def_buffs.append(TimedBuff(np_spec.party_def_up, 3))
                        if np_spec.party_np > 0:
                            ally.add_np(np_spec.party_np)
                        if np_spec.party_evade:
                            ally.evade_turns = max(ally.evade_turns, 1)
                    self._log(f"     * {attacker.name} 보구 [{np_spec.name}] 발동!")
                elif np_spec.kind == "aoe_debuff":
                    notes = []
                    for e in self.current_enemies:
                        if not e.alive:
                            continue
                        if np_spec.enemy_def_down > 0:
                            e.def_debuffs.append(TimedBuff(np_spec.enemy_def_down, 3))
                        if np_spec.enemy_charge_drain:
                            e.charge = max(0, e.charge - 1)
                        if np_spec.enemy_stun:
                            if e.stun_immune:
                                notes.append(f"{e.name}(스턴면역/차지감소)")
                            else:
                                e.stunned_turns = max(e.stunned_turns, 1)
                                notes.append(f"{e.name}(스턴+차지감소)")
                    self._log(f"     * {attacker.name} 보구 [{np_spec.name}] -> " + ", ".join(notes))
                elif np_spec.kind == "aoe_damage":
                    hit_logs = []
                    for e in self.current_enemies:
                        if not e.alive:
                            continue
                        dmg = attacker.atk * np_spec.mult * (atk_mult + e.def_down_total) * card_mult
                        dealt = min(e.hp, dmg)
                        e.hp -= dealt
                        total_dmg_dealt += dealt
                        if not e.alive:
                            kills_this_turn += 1
                            hit_logs.append(f"{e.name} {int(dealt)}(처치)")
                        else:
                            hit_logs.append(f"{e.name} {int(dealt)}")
                    if np_spec.party_np > 0:
                        for ally in self.servants:
                            ally.add_np(np_spec.party_np)
                    self._log(f"     * {attacker.name} 보구 [{np_spec.name}] -> " + ", ".join(hit_logs))
                elif np_spec.kind == "st_damage":
                    target = self._ensure_valid_target()
                    if target is not None:
                        dmg = attacker.atk * np_spec.mult * (atk_mult + target.def_down_total) * card_mult
                        dealt = min(target.hp, dmg)
                        target.hp -= dealt
                        total_dmg_dealt += dealt
                        if np_spec.enemy_def_down > 0 and target.alive:
                            target.def_debuffs.append(TimedBuff(np_spec.enemy_def_down, 3))
                        killed = not target.alive
                        if killed:
                            kills_this_turn += 1
                        self._log(
                            f"     * {attacker.name} 보구 [{np_spec.name}] -> "
                            f"{target.name}에게 {int(dealt)} 피해" + (" (처치!)" if killed else "")
                        )
            else:
                target = self._ensure_valid_target()
                if target is None:
                    break

                if card.card_type == "B":
                    base_dmg, base_np = 1.5, 0.0
                elif card.card_type == "A":
                    base_dmg, base_np = 1.0, 16.0
                else:
                    base_dmg, base_np = 0.85, 10.0

                first_dmg_bonus = 0.30 if first_color == "B" else (0.15 if first_color == "Q" else 0.0)
                first_np_bonus = 8.0 if first_color == "A" else (4.0 if first_color == "Q" else 0.0)
                q_chain_dmg = 0.15 if (same_color and first_color == "Q") else 0.0
                q_chain_np = 8.0 if (same_color and first_color == "Q") else 0.0

                dmg = (
                    attacker.atk
                    * (base_dmg * pos_dmg_mult[pos] * card_mult + first_dmg_bonus + q_chain_dmg)
                    * (atk_mult + target.def_down_total)
                )
                dealt = min(target.hp, dmg)
                target.hp -= dealt
                total_dmg_dealt += dealt
                if not target.alive:
                    kills_this_turn += 1

                np_gain = base_np * pos_np_mult[pos] + first_np_bonus + q_chain_np
                attacker.add_np(np_gain)

        # Brave Chain Extra Attack
        if brave_chain and self._ensure_valid_target() is not None:
            attacker = self.servants[cards[0].servant_idx]
            target = self._ensure_valid_target()
            if attacker.alive and target is not None:
                dmg = attacker.atk * 1.4 * (1.0 + attacker.atk_buff_total + target.def_down_total)
                dealt = min(target.hp, dmg)
                target.hp -= dealt
                total_dmg_dealt += dealt
                if not target.alive:
                    kills_this_turn += 1
                attacker.add_np(10.0)
                self._log(f"     * Extra Attack -> {target.name}에게 {int(dealt)} 피해")

        reward += 0.5 * (total_dmg_dealt / self.wave_initial_hp)
        reward += 1.0 * kills_this_turn

        # Wave clear check
        if self._ensure_valid_target() is None:
            reward += 3.0
            if self.current_wave_idx + 1 >= self.total_waves:
                speed_bonus = max(0.0, (self.max_turns - self.turn) * 0.2)
                reward += 15.0 + speed_bonus
                self.terminated = True
                self._log(f"=== 스테이지 클리어! (총 {self.turn}턴) ===")
                return reward, True, False

            self.current_wave_idx += 1
            self.target_enemy_idx = 0
            self.wave_initial_hp = max(1.0, sum(e.max_hp for e in self.current_enemies))
            for s in self.servants:
                s.tick_end_of_turn()
            self.turn += 1
            if self.turn > self.max_turns:
                reward -= 10.0
                self.truncated = True
                self._log(f"=== 최대 턴({self.max_turns}) 초과 패배 ===")
                return reward, False, True
            reward -= 0.3
            self._deal_hand()
            self._log(
                f"=== Wave {self.current_wave_idx + 1}/{self.total_waves} 진입: "
                + ", ".join(
                    f"{e.name}(HP {int(e.hp)}{', 스턴면역' if e.stun_immune else ''})"
                    for e in self.current_enemies
                )
                + " ==="
            )
            self._log_turn_header()
            return reward, False, False

        # Enemy Turn
        ally_deaths = 0
        for e in self.current_enemies:
            if not e.alive:
                continue
            if e.stunned_turns > 0:
                self._log(f"     ! {e.name} 스턴으로 행동 불가!")
                continue
            alive_allies = [s for s in self.servants if s.alive]
            if not alive_allies:
                break

            is_enemy_np = e.charge >= e.max_charge
            if is_enemy_np:
                e.charge = 0
                if e.np_aoe:
                    targets = alive_allies
                else:
                    taunters = [s for s in alive_allies if s.taunt_turns > 0]
                    targets = (
                        [taunters[0]]
                        if taunters
                        else [alive_allies[int(self.np_random.integers(len(alive_allies)))]]
                    )
                for t in targets:
                    if t.evade_turns > 0:
                        self._log(f"     ! {e.name} 보구 -> {t.name} 회피!")
                        continue
                    mit = max(0.2, 1.0 - t.def_buff_total)
                    dmg = e.atk * e.np_mult * mit
                    t.hp = max(0.0, t.hp - dmg)
                    t.add_np(12.0)
                    if not t.alive:
                        ally_deaths += 1
                        self._log(f"     ! {e.name} 보구 -> {t.name} {int(dmg)} 피해 (전투불능!)")
                    else:
                        self._log(f"     ! {e.name} 보구 -> {t.name} {int(dmg)} 피해")
            else:
                taunters = [s for s in alive_allies if s.taunt_turns > 0]
                target = (
                    taunters[0]
                    if taunters
                    else alive_allies[int(self.np_random.integers(len(alive_allies)))]
                )
                if target.evade_turns > 0:
                    self._log(f"     ! {e.name} 공격 -> {target.name} 회피!")
                else:
                    mit = max(0.2, 1.0 - target.def_buff_total)
                    dmg = e.atk * mit
                    target.hp = max(0.0, target.hp - dmg)
                    target.add_np(6.0)
                    if not target.alive:
                        ally_deaths += 1
                        self._log(f"     ! {e.name} 공격 -> {target.name} {int(dmg)} 피해 (전투불능!)")
                e.charge = min(e.max_charge, e.charge + 1)

        if ally_deaths > 0:
            reward -= 2.0 * ally_deaths

        if not any(s.alive for s in self.servants):
            reward -= 10.0
            self.terminated = True
            self._log(f"=== 아군 전멸 패배 (Turn {self.turn}) ===")
            return reward, True, False

        for s in self.servants:
            s.tick_end_of_turn()
        for e in self.current_enemies:
            e.tick_end_of_turn()

        self.turn += 1
        reward -= 0.3

        if self.turn > self.max_turns:
            reward -= 10.0
            self.truncated = True
            self._log(f"=== 최대 턴({self.max_turns}) 초과 패배 ===")
            return reward, False, True

        self._deal_hand()
        self._log_turn_header()
        return reward, False, False

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        action = int(action)
        mask = self.action_masks()
        if not mask[action]:
            raise ValueError(f"Invalid action {action} selected under current mask.")

        reward = 0.0
        terminated = False
        truncated = False

        if action < 9:
            s_idx = action // NUM_SKILLS
            sk_idx = action % NUM_SKILLS
            self._use_skill(s_idx, sk_idx)
        elif action < 14:
            c_idx = action - 9
            self.selected_actions.append(action)
            self.selected_cards.append(self.hand[c_idx])
        elif action < 17:
            s_idx = action - 14
            s = self.servants[s_idx]
            self.selected_actions.append(action)
            self.selected_cards.append(
                CommandCard(servant_idx=s_idx, card_type=s.np_spec.color, is_np=True)
            )
        else:
            # Target switch (17..19)
            e_idx = action - 17
            self.target_enemy_idx = e_idx
            self.target_switched_this_turn = True
            self._log(f"  -> 타겟 변경: {self.current_enemies[e_idx].name}")

        if len(self.selected_cards) == 3:
            reward, terminated, truncated = self._resolve_turn()

        return self._get_obs(), float(reward), terminated, truncated, self._get_info()

    def _get_obs(self) -> np.ndarray:
        obs = np.zeros(OBS_DIM, dtype=np.float32)
        idx = 0

        # 1. Global / Wave / Turn State (8 dims)
        remaining_waves = max(0, self.total_waves - (self.current_wave_idx + 1))
        obs[idx] = (self.current_wave_idx + 1) / float(MAX_WAVES)
        obs[idx + 1] = self.total_waves / float(MAX_WAVES)
        obs[idx + 2] = remaining_waves / float(MAX_WAVES)
        obs[idx + 3] = min(self.turn, self.max_turns) / float(self.max_turns)
        obs[idx + 4] = len(self.selected_cards) / 3.0
        if len(self.selected_cards) > 0:
            obs[idx + 5 + CARD_TO_IDX[self.selected_cards[0].card_type]] = 1.0
        idx += 8

        # 2. Allies with NP & Skill Effect Featurization (3 x 52 = 156 dims)
        for s in self.servants:
            if s.alive:
                obs[idx] = 1.0
                obs[idx + 1] = np.clip(s.hp / s.max_hp, 0.0, 1.0)
                obs[idx + 2] = np.clip(s.atk / REF_SERVANT_ATK, 0.0, 1.0)
                obs[idx + 3] = np.clip(s.np_gauge / 100.0, 0.0, 1.0)
                obs[idx + 4] = 1.0 if s.np_gauge >= 100.0 else 0.0
                obs[idx + 5] = np.clip(s.atk_buff_total / 1.5, 0.0, 1.0)
                obs[idx + 6] = np.clip(s.def_buff_total / 1.0, 0.0, 1.0)
                obs[idx + 7] = 1.0 if s.evade_turns > 0 else 0.0
                obs[idx + 8] = 1.0 if s.taunt_turns > 0 else 0.0
                obs[idx + 9] = np.clip(s.card_buff_total / 1.0, 0.0, 1.0)
            idx += ALLY_BASE_DIM

            # NP effect features (6 dims)
            if s.alive:
                obs[idx : idx + NP_FEAT_DIM] = s.np_spec.to_feature_vec()
            idx += NP_FEAT_DIM

            # Skill cooldown + 11 effect features per skill (3 x 12 = 36 dims)
            for sk_i, sk_spec in enumerate(s.skills):
                if s.alive:
                    obs[idx] = s.skill_cds[sk_i] / float(sk_spec.max_cd)
                    obs[idx + 1 : idx + 1 + SKILL_FEAT_DIM] = sk_spec.to_feature_vec()
                idx += 1 + SKILL_FEAT_DIM

        # 3. Enemies (3 x 9 = 27 dims)
        enemies = self.current_enemies if self.waves else []
        for e_i in range(NUM_ENEMY_SLOTS):
            if e_i < len(enemies) and enemies[e_i].alive:
                e = enemies[e_i]
                obs[idx] = 1.0
                obs[idx + 1] = np.clip(e.hp / e.max_hp, 0.0, 1.0)
                obs[idx + 2] = np.clip(e.hp / REF_BOSS_HP, 0.0, 1.0)
                obs[idx + 3] = np.clip(e.charge / float(e.max_charge), 0.0, 1.0)
                obs[idx + 4] = 1.0 if e.charge >= e.max_charge else 0.0
                obs[idx + 5] = e.tier
                obs[idx + 6] = 1.0 if e_i == self.target_enemy_idx else 0.0
                obs[idx + 7] = 1.0 if e.stunned_turns > 0 else 0.0
                obs[idx + 8] = 1.0 if e.stun_immune else 0.0
            idx += ENEMY_DIM

        # 4. Current Hand Command Cards (5 x 7 = 35 dims)
        for c_i in range(NUM_HAND_CARDS):
            if c_i < len(self.hand):
                c = self.hand[c_i]
                obs[idx + c.servant_idx] = 1.0
                obs[idx + 3 + CARD_TO_IDX[c.card_type]] = 1.0
                obs[idx + 6] = 1.0 if (9 + c_i) in self.selected_actions else 0.0
            idx += HAND_CARD_DIM

        return obs

    def _get_info(self) -> dict[str, Any]:
        is_win = self.terminated and any(s.alive for s in self.servants)
        return {
            "turn": self.turn,
            "current_wave": self.current_wave_idx + 1,
            "total_waves": self.total_waves,
            "win": is_win,
            "allies_alive": sum(1 for s in self.servants if s.alive),
            "party": [s.name for s in self.servants],
            "action_mask": self.action_masks(),
        }

    def render(self) -> str:
        return "\n".join(self.battle_log)
