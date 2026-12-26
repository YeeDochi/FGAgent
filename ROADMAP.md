# FGAgent Roadmap

FGO(Fate/Grand Order)의 비시스템(스토리/범용) 전투에서 에이전트가 현재 전황(남은 웨이브, 적 체력/차지, 아군 HP/NP, 스킬 쿨타임)을 판단해 **스킬 타이밍·NP 수급·보구 분배·생존기 대응**을 스스로 학습하는 강화학습 파이프라인 구축 로드맵입니다.

---

## Phase 1: MVP — 고정 3인 가변 웨이브 시뮬레이터 & 학습 검증 *(현재 단계)*

**목표:** Google Colab(Tesla T4)에서 10~20분 내 학습으로 **랜덤 에이전트 대비 승률 및 클리어 턴수의 뚜렷한 개선**을 검증한다.

- [x] `env/fgo_env.py`: `Gymnasium` 기반 초경량 FGO 전투 시뮬레이터 구현
  - 고정 3인 파티 (프렌드 AoE 캐리 / 서포터 / ST 서브딜러·탱커)
  - 1~3 가변 웨이브 & 적(잡몹/중보스/보스) 랜덤 생성
  - 커맨드 카드(B/A/Q), 퍼스트 카드 보너스, 컬러 체인, 브레이브 체인
  - NP 100% 보구 활성화 및 `action_masks()` 구현
  - 밸런스 1차 검증 완료 (랜덤 승률 ~50.0% / 10.3턴 vs 단순 휴리스틱 ~97.7% / 7.6턴)
- [x] `laplace/train.py`: `sb3-contrib` `MaskablePPO` 학습 스크립트 및 승률/평균 턴수/리워드 추이 로깅
- [x] `laplace/eval.py`: 랜덤 에이전트 vs 학습된 PPO 에이전트 100판 성능 비교 + 1판 턴별 전투 로그 출력
- [x] 로컬 CPU(2분 15초) / Colab T4 학습 실행 및 전/후 성능 검증 완료 (승률 100%, 평균 7턴대 클리어)

---

## Phase 2: 실제 공식 기반 FGO 코어 시뮬레이터 구축 (`simulator/`)

**목표:** 강화학습과 분리된 **정확한 FGO 전투 엔진**을 먼저 구축하여, 실제 서번트 데이터 연동 및 범용 전략 학습의 기반을 마련한다. (상세 설계: `simulator/docs/DESIGN.md`)

- [x] `simulator/docs/DESIGN.md`: 시뮬레이터 아키텍처 및 공개 공식 설계 문서 작성
- [x] `simulator/formulas.py`: 실제 FGO 데미지·NP 수급·오버킬·크리티컬 스타·클래스 상성 공식 구현
- [x] `simulator/models.py`: 데이터 기반 `Servant`, `Enemy`, `Skill`, `Effect`, `Buff` 모델 구현
- [x] `simulator/servant_pool.py` & `simulator/engine.py`: 실제 FGO 서번트 프리셋 풀 및 전투 엔진 구현 + 단위 테스트

---

## Phase 3: 범용 서번트 & 스킬 일반화 RL 에이전트 *(완료)*

**목표:** `simulator/`를 감싸는 RL 환경으로 전환하고, **서번트 조합이 바뀌어도 스킬·보구 효과 벡터를 보고 스스로 판단**하는 에이전트를 학습한다.

- [x] **스킬·보구 피처화 (Effect Vectorization)**
  - `env/fgo_sim_env.py`: `Discrete(56)` 행동 마스킹(서번트 스킬·마술예장·오더체인지·적 타겟팅·카드/보구) + `338차원` 정규화 관측
- [x] **서번트 풀 & 랜덤 파티 학습 (Domain Randomization)**
  - `data/atlas_servants_60.json` (14개 클래스 60명: 45명 학습 / 15명 미학습 평가 분리)
  - 미학습 서번트 15명 제로샷 100판 평가: **랜덤 62.0%(14.10T) → PPO 97.0%(11.84T)** 달성
- [x] **적 타겟 지정 액션 추가**
  - 보스나 차지 임박 적을 직접 지정할 수 있도록 액션 공간 확장

---

## Phase 4: 심화 기믹, Atlas Academy DB 연동 & 실전 어시스턴트 (장기)

**목표:** 실제 FGO 데이터와 연결하고 고난이도 기믹 및 실전 의사결정 보조 도구로 확장한다.

- [x] **Atlas Academy DB 연동:** 실제 FGO 서번트 스탯·스킬·보구 및 스토리 퀘스트 데이터 자동 파싱/로드 (`data/atlas_servants_60.json`, `load_servants`, `load_quest`)
- [x] **6인 파티 & 마술예장:** 후열 자동 교대, 칼데아 전투복 오더체인지
- [x] **천지인 상성 & 특공:** 숨은 속성·특성, 특공 보구와 특공 버프
- [x] **대상 특성 스킬, 적 패시브, 즉사**
- [x] **오버차지 1~5단계, 카드 내성**
- [x] **보구 1~5레벨, NP 200%·300%**
- [x] **심화 기믹 1차:** 무적관통/강화해제/대숙정방어/봉인
- [x] **심화 기믹 추가:** 브레이크 게이지 (`simulator/models.py`, `engine.py`, `quests.py`, `replay`, `env/fgo_sim_env.py`)
- [x] **실제 스토리 퀘스트 도전:** Atlas Academy 퀘스트 JSON 기반 PPO 전략 탐색 및 HTML 리플레이 (`laplace/quest_eval.py`, `data/quest_shinjuku_moriarty.json`)
- [x] **경량 ONNX 추론 변환:** `laplace/export_onnx.py` (`653.8 KB`, PyTorch 대비 100% 일치, CPU 평균 `0.023 ms`)
- [x] **실전 전투 추천 모드:** 현재 전투 상태 JSON/대화형 입력 시 최적의 스킬·오더체인지·타겟·카드 3장 조합을 추천하는 CLI 도구 (`server/advisor.py`)
