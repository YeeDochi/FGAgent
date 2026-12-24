# FGO Core Battle Simulator — 설계 문서 (`simulator/`)

## 1. 설계 목표
- **RL과 완전 분리된 순수 FGO 전투 엔진:** `Gymnasium`이나 `PyTorch` 의존성 없이 `numpy`만으로 동작하는 경량·고속 전투 시뮬레이터.
- **실제 FGO 공개 공식 준수:** 데미지, NP 수급, 오버킬, 크리티컬 스타, 클래스 상성을 실제 FGO 계산식 기반으로 구현.
- **데이터 기반(Data-driven) 설계:** 서번트·스킬·보구를 하드코딩하지 않고 구조화된 데이터(효과 리스트)로 정의하여, 추후 **Atlas Academy DB(JSON)** 로더와 **RL 스킬 피처화**를 자연스럽게 연결.

---

## 2. 모듈 구성
```text
simulator/
├── README.md          # 사용 설명서
├── __main__.py        # 예제 전투 (python -m simulator)
├── formulas.py        # 데미지, NP 수급, 스타 발생/분배, 클래스 계수·상성표
├── models.py          # Servant, Enemy, Skill, Effect, Buff, CommandCard 데이터 모델
├── engine.py          # 전투 상태 관리, 턴 루프, 스킬/카드/체인 실행, 적 행동, 웨이브 전환
├── servant_pool.py    # Atlas Academy 서번트 파서와 프리셋 풀
├── mystic_codes.py    # 마술예장 프리셋 (칼데아, 칼데아 전투복, 마술협회 제복)
├── quests.py          # Atlas Academy 퀘스트 → 적 웨이브 로더
├── features.py        # 스킬·보구 효과 → 고정 크기 행렬 (RL용)
├── replay.py          # 전투 녹화와 HTML 리플레이
├── benchmark.py       # 스트레스·결정론·속도 검증
├── data/              # 서번트 데이터, 한글 이름, 리플레이 화면 틀
└── docs/              # 설계 문서, 개선 기록, 작업 프롬프트
```

---

## 3. 실제 FGO 핵심 계산식 (`formulas.py`)

### 3.1 데미지 공식
- **일반 공격 (Command Card):**
  $$\text{Dmg} = \text{ATK} \times 0.23 \times \left(\text{CardBase} \times (1 + \text{CardMod}) + \text{FirstBuster}\right) \times \text{ClassAtk} \times \text{ClassAdv} \times (1 + \text{AtkMod} - \text{DefMod}) \times \text{CritMult} \times (1 + \text{CritMod}) \times \text{ExtraBonus} \times \text{Rand} + \text{BusterChainFlat}$$
  - `CardBase`: Buster `1.5 / 1.8 / 2.1`, Arts `1.0 / 1.2 / 1.4`, Quick `0.8 / 0.96 / 1.12`, Extra `1.0`
  - `FirstBuster`: 1st 카드가 Buster이면 그 턴의 모든 일반 카드·Extra에 `+0.5` (퍼스트 Arts/Quick 보너스도 동일)
  - `BusterChainFlat`: BBB 체인 시 `ATK × 0.2` 추가
  - `ExtraBonus`: 브레이브 체인 Extra 공격 시 동색 `3.5`, 이색 `2.0`
  - `CritMult`: 크리티컬 시 `2.0`, 일반 `1.0` (`CritMod`는 크리티컬일 때만 적용)
  - `Rand`: `0.9 ~ 1.1` 균등 난수
- **보구 공격 (Noble Phantasm):**
  $$\text{Dmg} = \text{ATK} \times 0.23 \times \text{NPMult} \times \text{NPCardBase} \times (1 + \text{CardMod}) \times \text{ClassAtk} \times \text{ClassAdv} \times (1 + \text{AtkMod} - \text{DefMod}) \times (1 + \text{NPMod}) \times \text{Rand}$$
  - 보구는 퍼스트 카드 보너스 및 위치 보너스 미적용, 크리티컬 불가.

### 3.2 NP 수급 공식
$$\text{NPGain} = \sum_{h=1}^{\text{Hits}} \text{BaseNPGain} \times \left(\text{CardNPBase} \times (1 + \text{CardMod}) + \text{FirstArts}\right) \times (1 + \text{NPGainMod}) \times \text{CritMult} \times \text{OverkillMult} \times \text{EnemyServerMod}$$
- `BaseNPGain`: 기본은 서번트 공통, 카드나 보구만 다른 서번트는 그 값을 사용
- `CardNPBase`: Arts `3.0 / 4.5 / 6.0`, Quick `1.0 / 1.5 / 2.0`, Buster `0.0`, Extra `1.0`
- `FirstArts`: 1st 카드가 Arts이면 `+1.0` (보구 제외)
- `OverkillMult`: 해당 히트 시점에 적 HP가 0 이하이면 `1.5`
- **아츠 체인(AAA):** 참여 서번트 NP `+20%` (퀵 체인과 함께 공격 전에 지급)
- **마이티 체인(B·A·Q):** 퍼스트 보너스 3종을 모두 적용
- NP가 99% 이상이면 100%로 보정
- **피격 NP:** 적 공격 피격 시 `BaseDefNP × Hits × (1 + NPGainMod)` 획득 (적 클래스별 `EnemyServerMod`도 적용)

### 3.3 크리티컬 스타 & 크리 확률
- **스타 발생:** 카드별 `BaseStarRate + CardStarBase × (1 + QuickMod) + FirstQuick(0.2) + Overkill(0.3)`를 히트 수만큼 누적. Quick 체인 시 `+20`개.
- **스타 분배 (턴 시작 시):** 배분된 5장의 카드에 `서번트 스타 집중도(Star Weight) + 랜덤 가중치` 비율로 스타 분배 (특정 색 카드만의 집중도 버프 반영, 집중도 하한 0) → 카드당 `0~10`개(크리 확률 `0% ~ 100%`).

### 3.4 클래스 계수 및 상성표
- **클래스 공격 계수 (`ClassAtk`):** 세이버/라이더 `1.0`, 아처 `0.95`, 랜서 `1.05`, 캐스터/어쌔신 `0.9`, 버서커/어벤저/룰러 `1.1`
- **클래스 상성 (`ClassAdv`):**
  - 3기사 순환 (세이버 → 랜서 → 아처 → 세이버: `2.0x` / 역상성 `0.5x`)
  - 4기사 순환 (라이더 → 캐스터 → 어쌔신 → 라이더: `2.0x` / 역상성 `0.5x`)
  - 버서커: 대다수 클래스 공격 `1.5x`, 피격 `2.0x`

### 3.5 천지인 상성과 특공
- **속성 상성:** 인 → 천 → 지 → 인 순으로 공격 `1.1x`, 역방향 `0.9x`. 성 ↔ 수는 서로 `1.1x`. 나머지와 속성 미지정은 `1.0x`. 클래스 상성과 곱해지며 적의 공격에도 적용.
- **위력 증가 (`POWER_UP`):** `(1 + PowerMod + CritMod 또는 NPMod)`로 같은 괄호에서 더함.
- **특공 버프:** `Effect.versus`의 특성 중 하나(`versus_all`이면 전부)를 상대가 가질 때만 적용. 공격력·방어력·크리티컬·보구 위력 버프에도 사용. 횟수제 버프는 조건이 맞은 공격에서만 소모.
- **특공 보구:** `special_traits` 중 하나를 가진 대상에게 `special_mult`를 별도로 곱함.
- 클래스와 속성도 특성으로 취급 (`classSaber`, `attributeSky`).
- **카드 내성 (`CARD_RES_UP` / `CARD_RES_DOWN`):** `CardMod = 공격자의 카드 강화 − 대상의 카드 내성`. 대미지, NP 수급, 스타 발생에 모두 반영.
- **대상 특성:** `Effect.needs`의 특성 중 하나를 갖고 `Effect.forbids`의 특성이 없는 대상에게만 적용.

### 3.6 오버차지
- **NP 게이지 상한 (`Servant.max_np`):** 보구 1레벨 `100%`, 2~4레벨 `200%`, 5레벨 `300%`. 99% 보정은 첫 100%에만 적용.
- **단계:** `NP 게이지 ÷ 100(내림) + 같은 턴에 바로 앞서 이어진 보구 수 + OVERCHARGE_UP`, 최대 5. 사이에 일반 카드가 끼면 연속 수가 0으로 돌아감(행동하지 못한 카드는 제외).
- **데이터:** `NoblePhantasm.overcharged`에 2~5단계 보구를 통째로 보관하고 `at_overcharge(단계)`로 선택. 비어 있으면 모든 단계가 같음.
- `OVERCHARGE_UP`은 보구를 쓸 때 횟수 1회를 소모.

### 3.7 즉사
- **확률:** `효과 확률 × 대상의 death_rate × (1 + DEATH_CHANCE − DEATH_RESIST)`. `DEATH_IMMUNE`이면 무효. 약체 내성·약체 무효와는 무관.
- 거츠가 있으면 되살아남. 스타·NP·오버킬은 발생하지 않음.
- **자기희생 보구 (`FORCE_DEATH`):** 항상 성공. 쓰러진 서번트의 남은 카드는 아무 일도 하지 않음. 그 보구로 마지막 웨이브가 끝나면 생존자가 없어도 승리.

---

## 4. 데이터 기반 스킬·버프 모델 (`models.py`)
각 스킬과 보구는 `list[Effect]`로 표현하여 엔진이 동일한 파이프라인으로 처리합니다.

| Effect / Buff 유형 | 파라미터 예시 | 대상 (`TargetType`) |
|---|---|---|
| `ATK_UP` / `DEF_UP` | `value`, `turns` | `SELF`, `ALL_ALLIES`, `ONE_ALLY` |
| `BUSTER_UP` / `ARTS_UP` / `QUICK_UP` | `value`, `turns` | `SELF`, `ALL_ALLIES`, `ONE_ALLY` |
| `NP_DMG_UP` / `CRIT_DMG_UP` / `NP_GAIN_UP` | `value`, `turns` | `SELF`, `ALL_ALLIES`, `ONE_ALLY` |
| `NP_CHARGE` / `HEAL` / `STAR_GAIN` | `value` | `SELF`, `ALL_ALLIES`, `ONE_ALLY` |
| `EVADE` / `INVULN` / `TAUNT` / `GUTS` | `turns` (또는 `times`), `value` | `SELF`, `ALL_ALLIES`, `ONE_ALLY` |
| `DEF_DOWN` / `ATK_DOWN` / `STUN` | `value`, `turns` | `ONE_ENEMY`, `ALL_ENEMIES` |

---

## 5. 턴 진행 흐름 (`engine.py`)
1. **턴 시작:** 15장 덱(생존 서번트 × 5장, 3턴 주기 리셔플)에서 5장 배분 + 이전 턴 획득 스타 분배
2. **스킬 & 타겟팅 페이즈:** 쿨타임 0인 스킬 발동 및 공격 대상 적 지정
3. **카드 선택 페이즈:** 커맨드 카드 5장 + NP ≥ 100% 보구 카드 중 3장 선택
4. **아군 공격 실행:** 1st/2nd/3rd 카드(보구 포함) 순차 실행 → 브레이브 체인 시 Extra 공격 → 전멸 시 즉시 웨이브 클리어
5. **적 턴 실행:** 생존 적 행동 (총 3행동을 적별 상한까지 분배, 차지 최대 시 보구. 보구를 쓰지 않은 적은 턴 종료 시 차지 +1)
6. **턴 종료:** 버프/디버프 지속 턴 감소, 스킬 쿨타임 -1, 전투불능 판정

---

## 6. 6인 파티와 마술예장
- 편성 순서대로 앞 3명이 전열(`party`), 나머지가 후열(`reserve`). 모든 `servant_idx`는 전열 자리 번호.
- **후열:** HP·NP·버프·쿨타임을 유지하며, 대기 중에는 턴이 진행되지 않음.
- **사망 교대:** 다음 턴 시작 시 후열 맨 앞 서번트가 빈자리에 등장. 후열이 비었으면 생존자 카드로 덱 재구성.
- **오더체인지:** `order_change(front_idx, back_idx)`. 교체된 서번트는 그 턴에 바로 스킬·카드 사용 가능.
- **카드:** 덱은 자리 기준(Chaldea와 동일). 배분된 5장과 3턴 주기는 유지되고, 해당 자리의 카드만 새 서번트의 같은 순번 카드로 바뀜. 손패에 그 자리의 카드가 있을 때만 스타를 새 집중도로 재분배(총량 유지).

---

## 7. 1차 구현 범위 밖 (추후 확장)
전체 목록과 영향을 받는 서번트 수는 [KNOWN_GAPS.md](KNOWN_GAPS.md)에 있습니다. 주요 항목:

- 조건부 효과, 상태이상별 내성, 전투 중 특성 부여
- 브레이크 게이지, 적 스킬과 AI 스크립트
