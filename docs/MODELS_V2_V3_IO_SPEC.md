# 3대 차세대 모델 입출력 규격서 (Laplace v2 · Sheba v2 · Trismegistus v3)

작성: 2026-12-31  
기준 파일: `models/laplace_v2_gdn.onnx`, `models/sheba_v2.onnx`, `models/trismegistus_v3.onnx`  
*(모든 텐서 Shape·Dtype은 `onnxruntime`으로 실제 `.onnx` 파일을 직접 로드해 교차 검증한 값입니다.)*

---

## 0. 모델 3기 한눈에 보기

| 구분 | Laplace v2 (전투 AI) | Sheba v2 (파티 편성 AI) | Trismegistus v3 (육성/진행 AI) |
| :--- | :--- | :--- | :--- |
| **ONNX 파일** | `models/laplace_v2_gdn.onnx` (`8.70 MB`) | `models/sheba_v2.onnx` (`3.44 MB`) | `models/trismegistus_v3.onnx` (`0.90 MB`) |
| **보조 테이블** | `models/v2_gdn_lookup.json` (`49 KB`) | `models/sheba_v2_tables.json` (`144 KB`) | 없음 (앱 `costs.json`·스토리 DB로 계산) |
| **역할 (규약)** | 전투 중 행동 결정 (`act`) | 퀘스트별 파티·예장·마술예장 1회 편성 (`party`) | 전투 전후 육성·파밍·출격 결정 (`next`) |
| **아키텍처** | 128d Relational Transformer + GDN 순환 메모리 | 12-스텝 자기회귀 포인터 (제약 마스킹 내장) | 192d Residual MLP |
| **호출 패턴** | 매 행동마다 호출 (`state_in` → `state_out` 유지) | **단일 1회 호출**로 6서번트+5예장+1마술예장 확정 | 한 단계 실행 후 재호출 |
| **Kotlin 레퍼런스** | `handoff_laplace_sheba_v2/kotlin_reference/ChaldeasV2Policy.kt` | `INTEGRATION_GUIDE.md` 3절 참고 | `trismegistus/train_v3_curriculum.py` 참고 |

---

## 1. Laplace v2 (`models/laplace_v2_gdn.onnx`)

> **⚠️ 핸드오프 문서(`INTEGRATION_GUIDE.md`) 대비 실제 ONNX 차이 3건 (실제 ONNX 기준 필수 준수):**
> 1. `global`: 문서 `[1, 10]` → **실제 `[1, 25]`**
> 2. 정수 입력 11종(`unit_class`, `buffs`, `who` 등): 문서 `int64` → **실제 전부 `int32`**
> 3. 출력 `value`: 문서 `[1]` → **실제 `[1, 2]`** (`[승률, 점수]`)

### 1.1 입력 텐서 (17개)

| 텐서명 | Shape | Dtype | 설명 |
| :--- | :--- | :--- | :--- |
| `global` | `[1, 25]` | `float32` | 턴, 웨이브, 스타, 영주 등 전역 수치 |
| `unit_numbers` | `[1, 24, 33]` | `float32` | 전장 12유닛(전열 아군 3 + 적 6 + 후열 3) + 후속 웨이브 적 12유닛 수치 |
| `unit_class` | `[1, 24]` | `int32` | 각 유닛 클래스 ID |
| `unit_attribute` | `[1, 24]` | `int32` | 각 유닛 속성(천/지/인/성/수) |
| `unit_exists` | `[1, 24]` | `bool` | 유닛 존재 여부 |
| `unit_effects` | `[1, 24, 4]` | `int32` | `v2_gdn_lookup.json`의 스킬 3개 + 보구 1개 행 인덱스 |
| `buffs` | `[1, 12, 16]` | `int32` | 전장 12유닛 × 16슬롯 버프 ID (`chaldeas/src/enums.rs` `BuffType` ID) |
| `buff_amount` | `[1, 12, 16, 3]` | `float32` | `[value, turns, count]` (`small(x)` 압축, 적 버프 value 미확인 시 `0`) |
| `buff_marks` | `[1, 12, 16, 4]` | `int32` | 버프 특성 마크 (없으면 `0`) |
| `who` | `[1, 6]` | `int32` | 아군 6기 `collectionNo % 512` (모르면 `0`) |
| `master` | `[1, 3]` | `int32` | 마스터 스킬 3개 행 인덱스 (`v2_gdn_lookup.json`) |
| `owner` | `[1, 5]` | `int32` | 손패 5장 주인 슬롯 (`0, 1, 2`) |
| `color` | `[1, 5]` | `int32` | 손패 5장 색 (`1=Arts, 2=Buster, 3=Quick`) |
| `np_color` | `[1, 3]` | `int32` | 전열 아군 3기 보구 색 (`1=Arts, 2=Buster, 3=Quick`) |
| `card` | `[1, 5, 2]` | `float32` | 손패 5장 `[crit_rate, np_gain_hint]` |
| `codes` | `[1, 5, 2]` | `int32` | 커맨드 코드(각인) 행 인덱스 (없으면 `0`) |
| `state_in` | `[1, 4, 32, 32]` | `float32` | GDN 순환 메모리 (**새 전투 시작 시 반드시 `0` 초기화**, 이후 이전 스텝의 `state_out` 전달) |

### 1.2 출력 텐서 (3개)

| 텐서명 | Shape | Dtype | 설명 |
| :--- | :--- | :--- | :--- |
| `logits` | `[1, 457]` | `float32` | 457개 행동 로짓 (합법 행동 마스킹 후 `argmax`) |
| `value` | `[1, 2]` | `float32` | 예상 승률·점수 |
| `state_out` | `[1, 4, 32, 32]` | `float32` | 갱신된 GDN 순환 메모리 |

### 1.3 457개 행동 인덱스 매핑
- `0..335`: 공격 카드 3장 트리플 (`ce.cards(a, b, c)` / `ChaldeasV2Policy.kt` `TRIPLES`)
- `336..416`: 전열 아군 스킬 (`336 + servant(0..2)*27 + skill(0..2)*9 + target(0..2)*3 + choice(0..2)`)
- `417..443`: 마스터 스킬 (`417 + skill(0..2)*9 + arg1(0..2)*3 + arg2(0..2)`, 오더체인지는 `arg1=전열`, `arg2=후열`)
- `444..449`: 영주 (`444 + kind(0=HP, 1=NP)*3 + target(0..2)`)
- `450..455`: 적 타겟 변경 (`450 + enemySlot(0..5)`)
- `456`: 패스/예비

---

## 2. Sheba v2 (`models/sheba_v2.onnx`)

- **특징:** 코스트 상한, 중복 금지, 프렌드 정확히 1명 제약이 ONNX 그래프 내부에 하드 마스킹으로 내장되어 있어 **단일 `session.run()` 1회 호출**로 100% 합법 파티를 반환.

### 2.1 입력 텐서 (14개)

| 텐서명 | Shape | Dtype | 설명 |
| :--- | :--- | :--- | :--- |
| `stage` | `[36]` | `float32` | 퀘스트 피처 (웨이브 수, 총/최대 HP, 보스, 인원/프렌드/코스트, 웨이브별 수·HP, HP 가중 클래스 16칸) |
| `svt_feats` | `[N_svt, 24]` | `float32` | `[보유 서번트..., 프렌드..., EMPTY 1행]` — 스탯·스킬·어펜드·보구색/유형·HP 가중 공방 상성·프렌드 선차지 |
| `svt_cno` | `[N_svt]` | `int64` | `collectionNo % 512` (EMPTY=`0`) |
| `svt_cost` | `[N_svt]` | `int64` | 보유 서번트 코스트 (프렌드·EMPTY=`0`) |
| `svt_is_friend` | `[N_svt]` | `bool` | 프렌드 여부 |
| `svt_is_empty` | `[N_svt]` | `bool` | 마지막 EMPTY 행만 `true` |
| `ce_feats` | `[N_ce, 10]` | `float32` | `[보유 예장..., EMPTY 1행]` — 코스트, 레어도, 풀돌, 레벨, ATK/HP, 선차지/보구뻥/카드뻥 |
| `ce_cost` | `[N_ce]` | `int64` | 예장 코스트 (EMPTY=`0`) |
| `ce_is_empty` | `[N_ce]` | `bool` | 마지막 EMPTY 행만 `true` |
| `mc_feats` | `[N_mc, 8]` | `float32` | `[mlv/10, has_oc, has_np, has_surv, has_atk, 0, 0, 0]` |
| `mc_ids` | `[N_mc]` | `int64` | `mysticCodeId % 512` |
| `cost_limit` | `[1]` | `int64` | 마스터 최대 코스트 |
| `places` | `[1]` | `int64` | 편성 가능 자리 수 (`min(6, own + friend)`) |
| `friend_allowed` | `[1]` | `bool` | 프렌드 허용 및 후보 1명 이상 여부 |

### 2.2 출력 텐서 (5개)

| 텐서명 | Shape | Dtype | 설명 |
| :--- | :--- | :--- | :--- |
| `svt_picks` | `[6]` | `int64` | 선택된 서번트 행 인덱스 (`places < 6` 또는 빈 슬롯은 EMPTY 인덱스) |
| `ce_picks` | `[5]` | `int64` | `svt_picks` 중 **보유 서번트 순서대로** 장착할 예장 행 인덱스 |
| `mc_pick` | `[1]` | `int64` | 선택된 마술예장 행 인덱스 |
| `win_score` | `[1]` | `float32` | 이 파티의 예상 승률 점수 (`0.0 ~ 1.0`) |
| `cost_used` | `[1]` | `int64` | 최종 사용 코스트 (`<= cost_limit` 보장) |

---

## 3. Trismegistus v3 (`models/trismegistus_v3.onnx`)

- **특징:** 시바 채점자(`Δwin`) 없이 계정·비용표·스토리 DB만으로 계산 가능한 338차원 입력을 받아 75개 육성/파밍/출격 행동을 결정.
- **앱 규약 연동 시 추가 필요 항목 (`NextQuestion`):** `upcoming`(앞으로 최대 30개 스토리 전투), `defeats`(현재 전투 누적 패배 수).

### 3.1 입출력 텐서

| 방향 | 텐서명 | Shape | Dtype | 설명 |
| :--- | :--- | :--- | :--- | :--- |
| Input | `obs` | `[batch, 338]` | `float32` | 전역 26칸 + 후보 서번트 12슬롯 × 26칸 |
| Input | `action_mask` | `[batch, 75]` | `float32` | 합법 행동 `1.0`, 불법 행동 `0.0` |
| Output | `masked_logits` | `[batch, 75]` | `float32` | 불법 행동 `-1e9` 마스킹된 로짓 (`argmax`로 선택) |

### 3.2 `obs[0..337]` 세부 구성
- **전역 `obs[0..25]` (26칸):**
  - `0..7`: `may_farm`, `ahead_mode`, `losses/3`, `defeats/5`, `log10(qp)/9`, `log10(1+embers)/4`, `cost_limit/120`, `main_level/90`
  - `8..15`: 현재 전투(`level/100`, `friend`, `boss`, `waves/3`, `log10(total_hp)/7`, `places/6`, `log10(top5_strength)/6`, `log10(upcoming_best_strength)/6`)
  - `16..24`: `upcoming[:1]`, `upcoming[:5]`, `upcoming[:30]` 각 3칸(`mean_lv/100`, `mean_log_hp/7`, `boss_ratio`)
  - `25`: `len(upcoming) / 30`
- **후보 서번트 12슬롯 `obs[26..337]` (슬롯당 26칸; 현재 전투 최강 6명 + 미래 가치 최상위 6명):**
  - `+0..+8`: `exists`, `rarity/5`, `lv/90`, `lv/cap`, `limit/4`, `tdLv/5`, `skillLvs[0..2]/10`
  - `+9..+13`: `can_lv`, `can_asc`, `can_sk[0..2]`
  - `+14..+19`: `log10(1+embers_to_cap)/3`, `has_next_asc`, `material_lack_ratio`, `qp_short_for_goal`, `has_collect_source`, `collect_ap/200`
  - `+20..+25`: `in_front`, `now_cur/2`, `raised_cur/5`, `now_later_mean/2`, `raised_later_mean/5`, `raised_later_max/5`

### 3.3 75개 행동 인덱스 매핑
- `0`: `Fight` (출격)
- `1..12`: `RaiseLevel(slot 0..11)`
- `13..24`: `Ascend(slot 0..11)`
- `25..60`: `RaiseSkill(slot 0..11, skill 0..2)` (`25 + slot*3 + skill`, 최대 Lv.9 — 전승결정 금지)
- `61..72`: `Collect(slot 0..11)` (해당 서번트 부족 재료의 최적 프리퀘/요일퀘 파밍)
- `73`: `Farm("ember")` (종화 일퀘)
- `74`: `Farm("qp")` (보물고 일퀘)
