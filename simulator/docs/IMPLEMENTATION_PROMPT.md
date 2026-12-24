# FGO Core Battle Simulator 구현용 마스터 프롬프트

아래 프롬프트를 그대로 복사해서 다른 AI 코딩 에이전트에 붙여넣어 사용하세요.

---

```markdown
# 목표
FGO(Fate/Grand Order)의 실제 공개 전투 공식을 충실히 반영한 **순수 Python + NumPy 기반 코어 전투 시뮬레이터(`simulator/`)**를 구현해 줘.
이 시뮬레이터는 향후 강화학습(`Gymnasium` / `MaskablePPO`) 환경과 실제 서번트 DB(Atlas Academy)를 연동할 핵심 엔진으로 쓰일 예정이므로, **RL 라이브러리(`gymnasium`, `torch` 등)에 의존하지 않고 순수 Python + `numpy`만으로 빠르고 결정론적(seed 기반)으로 동작**해야 해.

---

# 참고 위키 및 데이터 출처 (구현 시 반드시 공식/수치 교차 검증)
1. **FGO 전투 공식 위키 (데미지 · NP 수급 · 크리티컬 스타 · 클래스 상성):**
   - 전투/데미지 공식: https://fategrandorder.fandom.com/wiki/Combat_Mechanics
   - NP 수급/오버킬/피격 NP 공식: https://fategrandorder.fandom.com/wiki/NP_Generation
   - 크리티컬 스타 발생/집중도/분배 공식: https://fategrandorder.fandom.com/wiki/Critical_Stars
   - 클래스 공격 계수 및 상성표: https://fategrandorder.fandom.com/wiki/Class_Affinity
   - 한국어 용어/시스템 정리 참고: https://namu.wiki/w/Fate/Grand%20Order/%EC%A0%84%ED%88%AC
2. **실제 서번트 스탯 · 히트수 · NP 수급률 · 스킬 데이터 (Atlas Academy 공식 데이터마이닝 DB):**
   - API 문서: https://api.atlasacademy.io/docs
   - 웹 DB (KR/NA/JP): https://apps.atlasacademy.io/db/
   - 정적 JSON Export (KR): https://api.atlasacademy.io/export/KR/nice_servant.json
   - 정적 JSON Export (NA): https://api.atlasacademy.io/export/NA/nice_servant.json
3. **오픈소스 시뮬레이터/공식 참고:**
   - Mooncell Wiki: https://fgo.wiki/
   - Chaldea (오픈소스 FGO 시뮬레이터/플래너): https://github.com/chaldea-center/chaldea

---

# 프로젝트 구조 및 기존 설계 문서
현재 프로젝트의 `simulator/docs/DESIGN.md`를 먼저 읽고, 아래 모듈 구조대로 구현해 줘.

```text
simulator/
├── __init__.py
├── DESIGN.md              # 기존 설계 문서 (참고)
├── formulas.py            # 데미지, NP 수급, 오버킬, 스타 발생/분배, 클래스 계수/상성표
├── models.py              # Servant, Enemy, Skill, Effect, Buff, CommandCard 데이터 모델
├── servant_pool.py        # Atlas Academy 실제 수치 기반 샘플 서번트 8~10종 + JSON 파서 인터페이스
└── engine.py              # 전투 상태 관리, 15장 3턴 덱 순환, 타겟팅, 체인 실행, 적 AI, 웨이브 전환
tests/
└── test_simulator.py      # 공식 단위 테스트 및 다중 웨이브 통합 전투 테스트
```

---

# 필수 구현 스펙

## 1. `simulator/formulas.py` (실제 FGO 공개 공식)
- **클래스 공격 계수 (`CLASS_ATK_MOD`) & 상성표 (`CLASS_AFFINITY`)**:
  - 3기사(Saber, Archer, Lancer), 4기사(Rider, Caster, Assassin, Berserker), 엑스트라(Ruler, Avenger, Shielder) 반영.
- **일반 공격 데미지 공식**:
  - `ATK * 0.23 * (card_base * (1 + card_mod) + first_buster_bonus) * class_atk * class_adv * (1 + atk_mod - def_mod) * crit_mult * (1 + crit_mod) * extra_bonus * rand(0.9~1.1) + buster_chain_flat`
  - 위치별 배율(1st/2nd/3rd): Buster(`1.5/1.8/2.1`), Arts(`1.0/1.2/1.4`), Quick(`0.8/0.96/1.12`), Extra(`1.0`, 동색 `3.5x` / 이색 `2.0x`).
  - 1st 버스터 보너스 `+0.5`, BBB 체인 `ATK * 0.2` 추가, 크리티컬 `2.0x`.
- **보구(NP) 데미지 공식**:
  - `ATK * 0.23 * np_mult * np_card_base * (1 + card_mod) * class_atk * class_adv * (1 + atk_mod - def_mod) * (1 + np_dmg_mod) * rand(0.9~1.1)`
  - 퍼스트 카드 보너스·위치 배율·크리티컬 미적용.
- **히트 단위 NP 수급 및 오버킬 공식**:
  - 카드별 히트수(`hits`) 및 히트 비율(`hit_distribution`)에 따라 히트 단위로 적 HP를 차감하며, 해당 히트 시점에 적 HP <= 0이면 **오버킬 1.5배** 적용.
  - `base_np_gain * (card_np_base * (1 + arts_mod) + first_arts_bonus) * (1 + np_gain_mod) * crit_mult * overkill_mult * enemy_server_mod`
  - Arts 체인(AAA) 시 참여 서번트 NP `+20%`, 피격 시 방어 NP 수급(`base_def_np * hits * (1 + np_gain_mod)`).
- **크리티컬 스타 발생 및 분배**:
  - 히트 단위 스타 발생(1st Quick `+0.2`, Overkill `+0.3`, Quick 체인 `+10`).
  - 턴 시작 시 배분된 5장 카드에 서번트 스타 집중도(`star_weight`) + 랜덤 가중치(`50/20/20/0/0` 규칙 근사) 기반으로 스타 분배 → 카드당 `0~10`개(크리 확률 `0%~100%`).

## 2. `simulator/models.py` (데이터 기반 모델)
- 모든 스킬과 보구 효과를 하드코딩하지 말고 `Effect(effect_type, value, turns, target, probability=1.0)` 리스트로 정의할 것.
- 지원할 핵심 `EffectType`:
  - 버프: `ATK_UP`, `DEF_UP`, `BUSTER_UP`, `ARTS_UP`, `QUICK_UP`, `NP_DMG_UP`, `CRIT_DMG_UP`, `NP_GAIN_UP`, `EVADE`, `INVULN`, `TAUNT`, `GUTS`
  - 즉시 효과: `NP_CHARGE`, `HEAL`, `STAR_GAIN`
  - 디버프: `ATK_DOWN`, `DEF_DOWN`, `STUN`
- 각 서번트/스킬/보구가 향후 RL 관측 벡터로 쉽게 변환될 수 있도록 깔끔한 `dataclass` 구조 유지.

## 3. `simulator/servant_pool.py`
- Atlas Academy 기준 실제 수치를 참고한 대표 서번트 8~10종 프리셋 구현 (예: 아르토리아[세이버/AoE B], 에미야[아처/AoE B], 쿠 훌린[랜서/ST Q], 제갈공명[캐스터/서포터], 알트리아 캐스터[캐스터/아츠 서포터], 헤라클레스[버서커/ST B], 마슈[실더/탱커], 우시와카마루[라이더/ST Q] 등).
- 추후 `nice_servant.json`에서 기본 스탯·덱·히트수·NP 수급률을 불러올 수 있는 경량 로더 함수 스켈레톤 포함.

## 4. `simulator/engine.py`
- **15장 3턴 주기 커맨드 덱 순환** 구현 (생존 서번트 기준, 아군 사망 시 남은 카드로 재구성).
- 명시적 API 제공 (RL 래퍼나 CLI가 쉽게 호출할 수 있도록):
  - `reset(party, waves, seed)`
  - `set_target(enemy_idx)`
  - `use_skill(servant_idx, skill_idx, ally_target_idx=None)`
  - `execute_cards(card_choices: list[CardChoice]) -> TurnResult` (상세 전투 로그 및 데미지/NP/스타 통계 반환)
  - `get_valid_skills()`, `get_valid_cards()`
- 아군 공격 중 대상 적이 사망하면 남은 카드가 다음 생존 적을 자동 타겟팅(단, 같은 서번트의 브레이브 체인 중 오버킬 규칙 준수). 웨이브의 모든 적이 사망하면 즉시 다음 웨이브로 전환(적 턴 스킵).
- 적 턴: 차지 최대 시 적 보구 발동 후 차지 0 초기화, 아니면 일반 공격 후 차지 +1. 도발/회피/무적/거츠 정상 처리.

---

# 1차 구현 제외 범위 (복잡도 통제)
- 천·지·인·성·수 상성(Attribute) 및 세부 특공(Trait) 50여 종
- 강화해제, 강화무효, 무적관통, 대숙정방어, 브레이크 게이지
- 6인 파티 후열 교대 및 마스터 예장(오더체인지)

---

# 검증 기준 (구현 후 반드시 실행)
1. `pytest tests/test_simulator.py` 작성 및 전체 통과:
   - 데미지 공식 정확도 검증 (버스터/아츠/퀵, 퍼스트 보너스, 클래스 상성 2.0x/0.5x/1.5x, 크리티컬 2.0x, 보구 데미지)
   - 히트 단위 NP 수급 및 오버킬 1.5x 검증
   - 스타 분배 합계 및 크리 확률 범위(`[0, 100]%`) 검증
   - 15장 덱 3턴 순환 및 회피/무적/도발/거츠 동작 검증
   - 1~3 가변 웨이브 전투 100판 시뮬레이션 무결성 테스트 (에러/NaN/무한루프 없음)
2. 1판 샘플 전투를 실행해 턴별 로그(스킬, 카드, 크리 여부, 데미지, NP 수급, 스타 발생, 적 보구)가 깔끔하게 출력되는지 확인.
```
