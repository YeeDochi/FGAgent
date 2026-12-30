# FGA ↔ FGAgent Bridge API Specification (`v1.0`)

> **하네스와 모델의 규약은 [`HARNESS_MODEL_CONTRACT.md`](HARNESS_MODEL_CONTRACT.md)입니다.** 이 문서는 2026-12-30에 지운 파이썬 PC 하네스의 전투 전용 형식입니다.
>
> 지금은 `server/bridge_server.py`가 이 형식으로 답합니다. 통합 대시보드(`server/dashboard.py`)는 `/v1/health`와 `/v1/reload`만 부릅니다. `/v1/decide`와 `/v1/recommend-support`를 부르는 것은 저장소의 시험뿐이고, 앱(`android/`)은 이 서버를 쓰지 않습니다.

Fate-Grand-Automata (FGA, Android/Kotlin) 하네스와 **FGAgent** 정책 엔진(ONNX / MaskablePPO)이 서로 통신하기 위한 공식 계약 문서입니다.

- **Schema Version:** `1.0`
- **Transport:**
  - **Mode A (Local HTTP/JSON — 권장):** `http://127.0.0.1:8765` (PC ADB 포워딩 `adb reverse tcp:8765 tcp:8765` 또는 Termux 로컬 서버)
  - **Mode B (On-Device ONNX):** `models/fgo_sim_ppo_v9_best.onnx` (`653.8 KB`, `obs[B, 338]` + `action_mask[B, 56]` → `masked_logits[B, 56]`)를 FGA 앱 내부에서 `onnxruntime-android`로 직접 실행할 때도 동일한 액션 인덱스(`0..55`) 규격을 사용합니다.
- **Reference Server:** `python -m server.bridge_server --port 8765`

---

## 1. Endpoints

### `GET /v1/health`
서버 생존 여부와 로드된 모델 메타데이터를 확인합니다. `obs_dim`은 모델마다 다릅니다(기본 338, 토큰 모델 1611).

**Response `200 OK`**
```json
{
  "status": "ok",
  "schema_version": "1.0",
  "backend": "onnx",
  "model": "models/fgo_sim_ppo_v9_best.onnx",
  "obs_dim": 338,
  "num_actions": 56,
  "servants_indexed": 423
}
```

### `GET /v1/servants?q=<query>&limit=15`
Atlas Academy NA 전체 플레이어블 서번트 DB(423명)에서 이름·도감번호(`collectionNo`)로 서번트를 검색합니다. `party[].name` 대신 `party[].collection_no` 또는 `party[].servant_id`, 또는 별명(`castoria`, `koyan`, `oberon`, `junao`, `waver` 등)을 그대로 보내도 자동 매핑됩니다.

---

### `POST /v1/decide`
현재 전투 화면(FGA가 OCR/이미지 매칭으로 인식한 상태)을 전달하면, 이번 턴에 실행할 **스킬·오더체인지·타겟 지정·커맨드 카드 3장 조합**을 반환합니다.

#### Request Body (`BattleStateRequest`)
```json
{
  "schema_version": "1.0",
  "battle_id": "shinjuku-20261224-001",
  "mode": "turn_plan",
  "turn": 4,
  "wave": 3,
  "total_waves": 3,
  "stars": 18,
  "target_idx": 0,
  "mystic_code": "combat_uniform",
  "master_cooldowns": [0, 0, 0],
  "lookahead": true,
  "party": [
    {
      "slot": 0,
      "name": "artoria",
      "alive": true,
      "hp": 12800,
      "max_hp": 15150,
      "np": 85.0,
      "np_level": 1,
      "cooldowns": [0, 2, 0],
      "append2": 10,
      "append5": 1,
      "ce": "black_grail",
      "buffs": [
        { "type": "ATK_UP", "value": 0.3, "turns": 1.5, "times": null, "card": null, "versus": [] }
      ]
    },
    {
      "slot": 1,
      "name": "zhuge_liang",
      "alive": true,
      "hp": 11500,
      "max_hp": 14259,
      "np": 40.0,
      "cooldowns": [0, 0, 0]
    },
    {
      "slot": 2,
      "name": "cu_chulainn",
      "alive": true,
      "hp": 9593,
      "max_hp": 9593,
      "np": 60.0,
      "cooldowns": [0, 0, 3]
    }
  ],
  "reserve": [
    { "slot": 0, "name": "altria_caster", "hp": 13500, "np": 0.0, "cooldowns": [0, 0, 0] },
    { "slot": 1, "name": "heracles", "hp": 10327, "np": 0.0, "cooldowns": [0, 0, 0] },
    { "slot": 2, "name": "mash", "hp": 12877, "np": 0.0, "cooldowns": [0, 0, 0] }
  ],
  "enemies": [
    {
      "slot": 0,
      "name": "Moriarty",
      "class_name": "archer",
      "alive": true,
      "hp": 165000,
      "max_hp": 218960,
      "charge": 2,
      "charge_max": 3,
      "break_bars": [177905, 128550]
    },
    {
      "slot": 1,
      "name": "Enigma",
      "class_name": "assassin",
      "alive": true,
      "hp": 92000,
      "max_hp": 126537,
      "charge": 3,
      "charge_max": 3,
      "break_bars": [173988]
    }
  ],
  "remaining_waves": [],
  "hand": [
    { "index": 0, "servant_idx": 0, "card": "B", "crit_pct": 40 },
    { "index": 1, "servant_idx": 2, "card": "Q", "crit_pct": 30 },
    { "index": 2, "servant_idx": 2, "card": "B", "crit_pct": 20 },
    { "index": 3, "servant_idx": 1, "card": "A", "crit_pct": 10 },
    { "index": 4, "servant_idx": 0, "card": "A", "crit_pct": 0 }
  ]
}
```

#### 필드 규칙 (FGA OCR 친화 설계)
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `mode` | `"turn_plan"` \| `"next_action"` | 선택 (기본 `"turn_plan"`) | `"turn_plan"`: 이번 턴 스킬~카드 3장 전체 시퀀스 반환. `"next_action"`: 단일 행동 1개만 반환 (오더체인지 직후 화면을 다시 읽고 싶을 때 유용) |
| `party[].name` | `string` | 필수 | 프리셋 키(`"artoria"` 등) 또는 Atlas Academy 영문명(`"Altria Pendragon"`). 정적 스탯·스킬 효과는 FGAgent가 자동 조회 |
| `party[].cooldowns` | `int[3]` | 선택 | `0` = 사용 가능, `>0` = 남은 쿨타임. FGA에서 스킬 아이콘 활성 여부만 읽을 때는 `[0, 1, 0]`처럼 0/1로 넘겨도 동작 |
| `party[].append2`, `party[].append5` | `int` | 선택 (기본 `0`) | 어펜드 스킬 레벨 `0`(미해금) ~ `10`. `append2` = 마력장전(`np`를 생략했을 때의 시작 NP), `append5` = 스킬 재장전(이미 쿨타임이 도는 스킬은 재장전 횟수를 쓴 것으로 간주). 범위를 벗어나면 `warnings`에 표시하고 `0 ~ 10`으로 맞춤. `reserve[]`에도 사용 가능 |
| `party[].ce` | `string` \| `null` | 선택 (기본 없음) | 장착한 개념예장 키([§1.1](#11-개념예장-키-ce)). ATK/HP, 시작 NP, 지속 효과(흑성배의 보구 위력·HP 감소, 2030의 스타 등)를 반영. 모르는 키는 `warnings`에 표시하고 예장 없이 계산. `reserve[]`에도 사용 가능 |
| `party[].np` | `float` | 선택 (기본: 시작 NP) | `0.0 ~ 300.0` (100 이상이면 보구 활성화). **값을 보내면 항상 그 값이 우선**합니다. 못 읽었으면 `0`을 보내지 말고 생략하세요. 생략하면 `append2`와 `ce`의 시작 NP(둘 다 없으면 `0`)로 계산 |
| `party[].buffs`, `reserve[].buffs`, `enemies[].buffs` | `object[]` | 선택 (기본 `[]`) | 스킬·보구로 지금 걸려 있는 버프/디버프 목록([§1.3](#13-활성-버프-buffs)). 못 쓰는 항목은 `warnings`에 표시하고 그 항목만 무시 |
| `lookahead` | `bool` | 선택 (기본: 서버의 `--lookahead` 설정) | `true`: 시뮬레이터로 여러 수를 미리 두어 보고 이번 턴을 결정([§1.2](#12-lookahead-수읽기-모드)). `false`: 서버 기본값이 켜져 있어도 끔. `true`/`false` 이외의 값은 `422` |
| `remaining_waves` | `object[][]` | 선택 (기본 없음) | **현재 웨이브 다음**에 나올 웨이브들의 적 목록(순서대로). 마지막 웨이브면 `[]`. 형식은 [§1.2](#12-lookahead-수읽기-모드) |
| `quest` | `string` | 선택 (기본 없음) | 스토리 퀘스트 키(예: `"camelot_gawain"`, `simulator/story_quests.py`). 화면에 보이지 않는 적 스킬·특성·보구 효과·브레이크 효과, 필드, 오더 체인지 금지를 서버가 채웁니다. **보스전에서 수읽기를 쓰면 꼭 보내세요.** 현재 웨이브의 적 클래스가 다르면 `warnings`에 표시하고 무시 |
| `enemies[].class_name` | `string` | 필수 | `"saber"`, `"archer"`, `"lancer"`, `"rider"`, `"caster"`, `"assassin"`, `"berserker"`, `"ruler"`, `"avenger"`, `"shielder"`, `"alterEgo"`, `"moonCancer"`, `"foreigner"`, `"pretender"` |
| `enemies[].hp`, `name` | `int`, `string` | 선택 | 화면에서 못 읽으면 생략 가능. `hp`는 `max_hp`(없으면 100,000)로 가정하고 `warnings`에 표시 |
| `enemies[].break_bars` | `int[]` | 선택 | 남은 브레이크 게이지 HP 목록 (정확한 수치를 모르면 `[100000]`처럼 개수만 맞춰도 됨) |
| `hand[]` | `object[5]` | 필수 | `servant_idx`(`0..2`), `card`(`"B"`\|`"A"`\|`"Q"`), `stars`(`0..10`) 또는 `crit_pct`(`0..100`, 10 단위) 중 하나 |

---

#### Response Body (`DecisionResponse`, `200 OK`)

`mode == "turn_plan"` 예시:
```json
{
  "schema_version": "1.0",
  "battle_id": "shinjuku-20261224-001",
  "mode": "turn_plan",
  "actions": [
    {
      "type": "order_change",
      "front_idx": 2,
      "back_idx": 0,
      "raw_action": 42,
      "confidence": 0.318
    },
    {
      "type": "servant_skill",
      "servant_idx": 1,
      "skill_idx": 0,
      "ally_target_idx": 0,
      "raw_action": 9,
      "confidence": 0.187
    },
    {
      "type": "set_target",
      "enemy_idx": 1,
      "raw_action": 46,
      "confidence": 0.412
    },
    {
      "type": "card_chain",
      "cards": [
        { "kind": "card", "hand_idx": 1, "raw_action": 49, "confidence": 0.210 },
        { "kind": "np", "servant_idx": 0, "raw_action": 53, "confidence": 0.716 },
        { "kind": "card", "hand_idx": 2, "raw_action": 50, "confidence": 0.659 }
      ]
    }
  ],
  "latency_ms": 1.42,
  "warnings": []
}
```
Lookahead로 결정한 응답에는 `"lookahead_used": true`가 추가됩니다. 이때도 `confidence`는 정책 모델 단독의 확률이므로 낮을 수 있습니다.

#### Action Type ↔ FGA 매핑표
| `action.type` | 필드 | FGA 실행 동작 |
|---|---|---|
| `servant_skill` | `servant_idx` (`0..2`), `skill_idx` (`0..2`), `ally_target_idx` (`0..2` \| `null`) | `Battle.useSkill(servant, skill, target)` |
| `master_skill` | `skill_idx` (`0..2`), `ally_target_idx` (`0..2` \| `null`) | `Battle.useMasterSkill(skill, target)` |
| `order_change` | `front_idx` (`0..2`), `back_idx` (`0..2`) | `Battle.orderChange(front, back)` — **주의:** 오더체인지 후 카드가 바뀌므로 FGA가 안전하게 동작하려면 오더체인지 직후 `/v1/decide`를 한 번 더 호출하는 것을 권장 |
| `set_target` | `enemy_idx` (`0..2`) | `Battle.chooseTarget(enemy)` |
| `card_chain` | `cards[3]` (`kind: "card"` with `hand_idx: 0..4`, or `kind: "np"` with `servant_idx: 0..2`) | 공격 버튼 탭 → `cards` 순서대로 3장 탭 |

### 1.1 개념예장 키 (`ce`)
| 키 | 예장 |
|---|---|
| `kaleidoscope` | Kaleidoscope |
| `kaleidoscope_mlb` | Kaleidoscope (MLB) |
| `black_grail` | The Black Grail |
| `black_grail_mlb` | The Black Grail (MLB) |
| `imaginary_element` | Imaginary Element |
| `imaginary_element_mlb` | Imaginary Element (MLB) |
| `fragment_of_2030` | A Fragment of 2030 |
| `fragment_of_2030_mlb` | A Fragment of 2030 (MLB) |
| `golden_sumo` | Golden Sumo |
| `aerial_drive` | Aerial Drive |
| `prisma_cosmos` | Prisma Cosmos |
| `prisma_cosmos_mlb` | Prisma Cosmos (MLB) |
| `poster_girl` | Poster Girl |
| `volumen_hydrargyrum` | Volumen Hydrargyrum |
| `holy_night_supper` | Holy Night Supper |
| `cranking` | First Day of Filming |
| `traces_of_christmases_past` | Traces of Christmases Past |
| `ocean_flyer` | Ocean Flier |
| `first_sunrise` | First Sunrise |
| `devilish_bodhisattva` | Devilish Bodhisattva |
| `fondant_au_chocolat` | Fondant au Chocolat |

`_mlb`는 한계돌파 버전입니다. `golden_sumo`, `aerial_drive`와 `holy_night_supper`부터 아래 7종은 한계돌파, `poster_girl`, `volumen_hydrargyrum`은 명함 수치입니다. 턴 제한 효과는 `turn`만큼 지난 것으로 계산합니다(전열은 1턴부터 있었다고 가정).

### 1.2 Lookahead (수읽기 모드)
`"lookahead": true`이면 정책의 즉답 대신, 시뮬레이터에서 여러 후보 턴을 다음 웨이브까지 진행해 보고 가장 좋은 턴을 고릅니다. 1웨이브에 스킬과 보구를 모두 쓰지 않고 3턴 클리어에 필요한 자원을 남기는 것이 목적입니다. `mode`와 `cards_only`는 그대로 동작하고, 계산 시간은 보통 수십~수백 ms입니다.

뒤 웨이브의 적을 모르면 HP 10,000짜리 적 1명으로 가정해 과소평가하므로, 아는 경우 `remaining_waves`를 반드시 함께 보내세요.

```json
{
  "wave": 1,
  "total_waves": 3,
  "lookahead": true,
  "enemies": [{ "name": "Knight", "class_name": "saber", "hp": 15000 }],
  "remaining_waves": [
    [{ "name": "Lancer", "class_name": "lancer", "max_hp": 60000 }],
    [{ "name": "Boss", "class_name": "archer", "max_hp": 120000, "charge_max": 3, "break_bars": [80000], "np_aoe": true }]
  ]
}
```

- 서버를 `--lookahead --to-the-end`로 켜면 몇 턴이 아니라 **전투가 끝날 때까지** 두어 보고 이길 확률이 높은 턴을 고릅니다. 더 강하지만 한 요청에 보통 몇 초, 길면 10초 넘게 걸리므로 클라이언트의 대기 시간을 30초로 잡으세요. 남은 웨이브를 모르면 약한 적으로 가정하므로 `remaining_waves`가 더 중요합니다.
- 적 필드는 `enemies[]`와 같습니다: `name`, `class_name`, `max_hp`, `atk`, `charge_max`, `break_bars`, `np_aoe`. 아직 등장하지 않았으므로 HP는 `max_hp`로 가득 찬 상태로 시작합니다(`max_hp`가 없으면 `hp`를 대신 사용, 둘 다 없으면 100,000으로 가정하고 `warnings`에 표시).
- 전체 웨이브 수는 `total_waves`와 `wave + remaining_waves 길이` 중 큰 값입니다. 모자란 웨이브는 위의 약한 적으로 채웁니다.
- **`buffs`도 함께 보내세요.** 요청은 매번 독립적으로 계산되므로, 앞 턴이나 같은 턴의 앞선 요청에서 건 버프는 [`buffs`](#13-활성-버프-buffs)로 알려야 합니다. 생략하면 화력을 과소평가해 스킬을 더 쓰거나 3턴 클리어를 놓칠 수 있습니다.
- 빈 웨이브(`[[]]`)나 목록이 아닌 값은 `422`입니다.
- 지운 PC 하네스는 이 값과 `append2`, `append5`, `ce`, `lookahead`를 `harness_config.json`에서 채웠습니다. 지금은 부르는 쪽이 직접 넣습니다.

### 1.3 활성 버프 (`buffs`)
`party[]`, `reserve[]`, `enemies[]`의 각 유닛에 **지금 걸려 있는** 버프/디버프입니다. `lookahead`를 쓰지 않아도 반영됩니다.

```json
"buffs": [
  { "type": "ATK_UP", "value": 0.3, "turns": 2.5, "times": null, "card": null, "versus": [] },
  { "type": "CRIT_DMG_UP", "value": 0.5, "turns": 2.5, "card": "B" },
  { "type": "INVULN", "turns": 3, "times": 1 }
]
```

| 필드 | 타입 | 설명 |
|---|---|---|
| `type` | `string` | 필수. `simulator.EffectType` 이름: `ATK_UP`, `DEF_UP`, `BUSTER_UP`, `ARTS_UP`, `QUICK_UP`, `NP_DMG_UP`, `CRIT_DMG_UP`, `POWER_UP`(특공), `NP_GAIN_UP`, `INVULN`, `EVADE`, `GUTS`, `ATK_DOWN`, `DEF_DOWN`, `STUN` 등 |
| `value` | `float` | 기본 `0`. 비율은 소수(`0.3` = 30%). `NP_REGEN`은 NP%, `DAMAGE_PLUS`·`GUTS`·`HP_REGEN` 등은 수치 그대로 |
| `turns` | `float` | 남은 턴. 아군 턴이 끝날 때와 적 턴이 끝날 때 `0.5`씩 줄어듭니다. 공격 버프는 시전한 쪽의 턴이 끝날 때 사라지므로 3턴짜리를 막 쓴 직후는 `2.5`이고, 화면에 보이는 정수를 그대로 보내도 아군 공격 횟수는 같습니다. `0.5` 단위로 올림. 생략·`null`·음수 = 턴 제한 없음 |
| `times` | `int` \| `null` | 남은 횟수(회피 1회 등). `null` = 횟수 제한 없음 |
| `card` | `"B"` \| `"A"` \| `"Q"` \| `"EX"` \| `null` | 특정 카드에만 적용되는 버프 |
| `versus` | `string[]` | 이 특성 중 하나를 가진 상대에게만 적용(Atlas 특성명). 예: `["dragon"]`, `["classSaber"]` |

- **넣지 않는 것:** 클래스/패시브 스킬과 개념예장(`ce`) 효과는 서버가 직접 계산하므로 중복해서 보내지 마세요. `"passive": true`인 항목은 조용히 무시합니다.
- **드문 조건(선택):** `versus_all`, `states`, `grants`(`TRAIT_*`, `FIELD_*`), `on`, `while_field`, `while_has`, `while_hp`, `hp_scale`, `per_state`는 `simulator.models.Buff`의 같은 이름 필드입니다.
- **무시되는 것(`warnings` 표시):** 모르는 `type`, 즉시 효과(`NP_CHARGE` 등), 다른 효과를 발동시키는 `TRIGGER_*`, 이미 끝난 버프, 형식이 잘못된 값. 나머지 버프는 그대로 적용합니다.
- **지운 PC 하네스는 이렇게 채웠습니다.** 지금은 부르는 쪽이 직접 넣습니다. 사용한 서번트/마스터 스킬의 효과를 시뮬레이터 데이터에서 찾아 기록하고, 매 턴 1턴씩 줄이며, 후열 서번트의 버프는 멈춰 뒀습니다. 성공 확률이 50%를 넘는 효과는 걸린 것으로 봤습니다. 추적하지 않은 것: 보구 효과, 적이 건 버프/디버프, `TRIGGER_*`. 적의 공격으로 소모된 회피·무적·거츠 횟수도 화면에서 알 수 없어 턴이 끝날 때까지 남은 것으로 봤습니다.

---

### `POST /v1/recommend-support`
내 파티(서포트 제외)에 어떤 **프렌드 서포트**를 넣어야 가장 잘 클리어하는지, 후보마다 시뮬레이터로 전투를 돌려 순위를 매깁니다. `--api-key`를 설정했다면 `/v1/decide`와 똑같이 인증이 필요합니다.

```json
{
  "my_servants": [{ "name": "arcueid", "ce": "kaleidoscope_mlb", "np_level": 2, "append5": 1 }, "koyan"],
  "candidates": ["koyan", "castoria", "skadi", "oberon"],
  "quest_waves": null,
  "support_slot": 2,
  "n_eval": 2,
  "use_lookahead": true
}
```

| 필드 | 기본값 | 설명 |
|---|---|---|
| `my_servants` | 필수 | 서포트를 뺀 진형 순서대로 1~6명. 이름·별명·도감번호, 또는 `name`과 선택 필드 `ce`([키](#11-개념예장-키-ce)), `np_level`, `skill_levels`(3개), `append2`, `append5`를 담은 객체. 생략한 값은 보구 1, 스킬 10/10/10, 어펜드 잠김 |
| `candidates` | 주요 서포트 8명 | `my_servants`와 같은 형식. 못 쓰는 후보는 건너뛰고 `warnings`에 표시 |
| `quest_waves` | 3웨이브 파밍 | 웨이브 목록. 적 필드는 `remaining_waves`와 같고 웨이브당 1~3명, `max_hp` 필수. 기본 퀘스트는 웨이브 합계 HP 25,000/45,000/80,000(상성 없는 적 3명) |
| `support_slot` | `2` | 서포트가 들어갈 전열 슬롯(`0..2`). 그 자리부터의 서번트는 한 칸씩 뒤로 밀리고, 이미 6명이면 그 자리의 서번트를 대체. 파티가 짧으면 바로 다음 자리 |
| `n_eval` | `2` | 후보마다 치르는 전투 수(1~20). 모든 후보가 같은 시드를 사용 |
| `use_lookahead` | `false` | 수읽기로 플레이. 정책 단독은 3턴 루프를 거의 찾지 못해 순위가 부정확하므로, 몇 초 기다릴 수 있으면 `true` 권장(8명 기준 약 0.5초 → 약 4초). 서버의 `--lookahead` 설정과는 무관 |

**Response `200 OK`** (`rankings`는 1위부터, `recommended`는 그 첫 항목)
```json
{
  "recommended": {
    "rank": 1, "name": "Koyanskaya of Light", "class_name": "assassin", "candidate": "koyan",
    "win_rate": 1.0, "three_turn_rate": 1.0, "avg_turns": 3.0, "avg_damage_ratio": 1.0, "score": 135.0,
    "reason": "won 2/2, 2/2 within 3 turns, 3.0 turns on average; gives NP_CHARGE, POWER_UP, COOLDOWN_DOWN"
  },
  "rankings": ["..."],
  "elapsed_ms": 1843.2,
  "warnings": []
}
```
순위는 승률 → 3턴 클리어율 → 평균 턴(승리한 전투만, 없으면 `null`) → 적 HP 제거 비율 순으로 비교합니다. `score`는 생존자 수도 반영한 참고용 점수라 순위와 다를 수 있습니다. `candidate`는 요청에 보낸 값 그대로입니다. `my_servants`가 없거나 비었거나 알 수 없는 서번트가 있으면, 또는 쓸 수 있는 후보가 하나도 없으면 `400`입니다.

---

## 2. Raw Action Index 규격 (`Discrete(56)`)
온디바이스 ONNX 직접 추론 또는 디버깅 시 사용하는 고정 인덱스 맵입니다.

| 범위 | 의미 | 인코딩 공식 |
|---|---|---|
| `0 .. 26` | 서번트 스킬 | `servant_idx * 9 + skill_idx * 3 + ally_target_idx` (비지정 스킬은 `ally_target_idx = 0`) |
| `27 .. 35` | 마스터 스킬 | `27 + skill_idx * 3 + ally_target_idx` |
| `36 .. 44` | 오더 체인지 | `36 + front_idx * 3 + back_idx` |
| `45 .. 47` | 적 타겟 변경 | `45 + enemy_idx` |
| `48 .. 52` | 일반 커맨드 카드 | `48 + hand_idx` |
| `53 .. 55` | 서번트 보구 | `53 + servant_idx` |

---

## 3. FGA 하네스 권장 루프 (Pseudocode)

```kotlin
// FGA Battle Loop (Kotlin 측 하네스)
while (battleOngoing) {
    val state = captureBattleStateFromScreen() // OCR/템플릿 매칭으로 HP/NP/쿨타임/적/카드 수집
    val resp = httpPost("http://127.0.0.1:8765/v1/decide", state)

    for (act in resp.actions) {
        when (act.type) {
            "servant_skill" -> clickServantSkill(act.servantIdx, act.skillIdx, act.allyTargetIdx)
            "master_skill"  -> clickMasterSkill(act.skillIdx, act.allyTargetIdx)
            "set_target"    -> clickEnemyTarget(act.enemyIdx)
            "order_change"  -> {
                clickOrderChange(act.frontIdx, act.backIdx)
                break // 오더체인지 후 전열·카드가 바뀌므로 화면 재인식 후 /v1/decide 재호출 권장!
            }
            "card_chain"    -> {
                clickAttackButton()
                act.cards.forEach { card ->
                    if (card.kind == "np") clickNp(card.servantIdx)
                    else clickCommandCard(card.handIdx)
                }
            }
        }
    }
    waitForNextTurn()
}
```

> **Tip (카드 인식 타이밍):** FGO에서는 `Attack` 버튼을 눌러야 5장 커맨드 카드가 보입니다.
> - **1단계 (스킬 페이즈):** 아직 카드를 모를 때는 `hand`를 생략하거나 더미 5장을 보내고, `mode: "turn_plan"`에서 반환된 `card_chain` 직전의 스킬/오첸/타겟만 실행
> - **2단계 (카드 페이즈):** `Attack` 버튼을 눌러 5장 카드를 읽은 뒤 `hand`를 채워 `/v1/decide`를 한 번 더 호출해 `card_chain` 실행 (스킬 쿨타임이 이미 돌았거나 `cards_only: true` 옵션을 주면 카드 3장만 반환)

---

## 4. 에러 응답 규격
모든 에러는 JSON으로 반환됩니다.
- `400 Bad Request`: 잘못된 JSON 형식 또는 필수 필드 누락
- `422 Unprocessable Entity`: 알 수 없는 서번트/클래스 이름 또는 유효하지 않은 슬롯 번호
- `500 Internal Server Error`: 내부 추론 오류

```json
{
  "error": "invalid_request",
  "detail": "Unknown servant 'foo'"
}
```
