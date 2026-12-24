# FGA ↔ FGAgent Bridge API Specification (`v1.0`)

Fate-Grand-Automata (FGA, Android/Kotlin) 하네스와 **FGAgent** 정책 엔진(ONNX / MaskablePPO)이 서로 통신하기 위한 공식 계약 문서입니다.

- **Schema Version:** `1.0`
- **Transport:**
  - **Mode A (Local HTTP/JSON — 권장):** `http://127.0.0.1:8765` (PC ADB 포워딩 `adb reverse tcp:8765 tcp:8765` 또는 Termux 로컬 서버)
  - **Mode B (On-Device ONNX):** `models/fgo_sim_ppo_best.onnx` (`653.8 KB`, `obs[B, 338]` + `action_mask[B, 56]` → `masked_logits[B, 56]`)를 FGA 앱 내부에서 `onnxruntime-android`로 직접 실행할 때도 동일한 액션 인덱스(`0..55`) 규격을 사용합니다.
- **Reference Server:** `python bridge_server.py --port 8765`

---

## 1. Endpoints

### `GET /v1/health`
서버 생존 여부와 로드된 모델 메타데이터를 확인합니다.

**Response `200 OK`**
```json
{
  "status": "ok",
  "schema_version": "1.0",
  "backend": "onnx",
  "model": "models/fgo_sim_ppo_best.onnx",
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
  "party": [
    {
      "slot": 0,
      "name": "artoria",
      "alive": true,
      "hp": 12800,
      "max_hp": 15150,
      "np": 85.0,
      "np_level": 1,
      "cooldowns": [0, 2, 0]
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
| `party[].append2`, `party[].append5` | `int` | 선택 (기본 `0`) | 어펜드 스킬 레벨 `0`(미해금) ~ `10`. `append2` = 마력장전(`np`를 생략했을 때의 시작 NP), `append5` = 스킬 재장전. `reserve[]`에도 사용 가능 |
| `party[].np` | `float` | 선택 (기본 `0`) | `0.0 ~ 300.0` (100 이상이면 보구 활성화) |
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

#### Action Type ↔ FGA 매핑표
| `action.type` | 필드 | FGA 실행 동작 |
|---|---|---|
| `servant_skill` | `servant_idx` (`0..2`), `skill_idx` (`0..2`), `ally_target_idx` (`0..2` \| `null`) | `Battle.useSkill(servant, skill, target)` |
| `master_skill` | `skill_idx` (`0..2`), `ally_target_idx` (`0..2` \| `null`) | `Battle.useMasterSkill(skill, target)` |
| `order_change` | `front_idx` (`0..2`), `back_idx` (`0..2`) | `Battle.orderChange(front, back)` — **주의:** 오더체인지 후 카드가 바뀌므로 FGA가 안전하게 동작하려면 오더체인지 직후 `/v1/decide`를 한 번 더 호출하는 것을 권장 |
| `set_target` | `enemy_idx` (`0..2`) | `Battle.chooseTarget(enemy)` |
| `card_chain` | `cards[3]` (`kind: "card"` with `hand_idx: 0..4`, or `kind: "np"` with `servant_idx: 0..2`) | 공격 버튼 탭 → `cards` 순서대로 3장 탭 |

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
