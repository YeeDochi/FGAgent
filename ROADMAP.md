# FGAgent (Laplace) Roadmap

> **요구사항은 [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md)가 기준입니다.** 이 문서는 지난 계획입니다.

새 계정에서 FGO 메인 스토리를 **전투·파티 편성·프렌드 선택·서번트 육성·소환**까지 AI가 스스로 돌파하고, PC 없이 **단독 안드로이드 앱(Laplace)**으로 실행하는 전체 로드맵입니다.

세부 남은 작업은 [`TODO.md`](TODO.md), 에이전트 간 협업 상세 기록은 [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md)를 참고하세요.

---

## Phase 1: MVP 전투 시뮬레이터 & PPO 검증 *(완료)*
- [x] `env/fgo_env.py`: 초경량 3인 가변 웨이브 전투 환경 및 행동 마스킹 구현
- [x] `laplace/train.py` / `laplace/eval.py`: `MaskablePPO` 학습·평가 파이프라인 구축

## Phase 2: 칼데아스(CHALDEAS) 공식 기반 전투 시뮬레이터 *(완료)*
- [x] `simulator/`: 실제 FGO 데미지·NP·스타·상성·브레이크·버프 공식 구현 (NA 99.21% / JP 97.93%)
- [x] 메인 스토리 1,195+ 전투 DB 및 스토리 보스 12종(`simulator/story_quests.py`) 구현
- [x] `data/servant_rankup_mats.json`: 421명 재림·스킬 재료 표 및 258명 강화퀘·막간 전/후 데이터 구축

## Phase 3: 라플라스(LAPLACE) 범용 전투 모델 *(1차 완료 → v2 고도화 예정)*
- [x] 338차원 MLP (`fgo_sim_ppo_v9_best.onnx`, 미학습 63명 100%)
- [x] 1,611차원 Attention (`fgo_sim_token_v1_best.onnx`, `DraftEnv` 연동, 12종 보스 33/60, 안드로이드 온디바이스 12/12 100% 패리티)
- [ ] **v2:** Colab GPU (`colab-mcp`) 장기 학습으로 2부 고난도 보스 돌파력 강화

## Phase 4: 시바(SHEBA) 편성·프렌드 모델 *(v3 보정 완료 → v4 어텐션 예정)*
- [x] `sheba/deck_builder.py` + `sheba/deck_net.py`: 445차원 MLP 온디바이스 ONNX (`models/deck_net.onnx`)
- [x] `sheba_mlp_v3` 승률 과대평가 보정 완료 (2부 선택 파티 오차 `+18.9%p → +2.2%p`, Spearman `0.903`, Pairwise `70.8%`)
- [x] `sheba_mlp_v5`: 모델이 고른 파티를 `token_v1`으로 싸우게 해 두 번에 걸쳐 모은 7만 2천 덱으로 학습 (2부 고른 파티의 승률 69.7% → 72.7%)
- [x] `strengthened_skills` / `strengthened_np` 강화퀘 전/후 상태 `deck_builder`·`orchestrator` 연결
- [ ] **v4:** `sheba_token_v3` (9-토큰 Attention) 2부 프렌드 비교 쌍 학습 및 정식화

## Phase 5: 트리스메기스투스(TRISMEGISTUS) 육성 모델 & 자율 루프 *(v2 RL 적용)*
- [x] v1 (212d → 28a, 107 KB ONNX, 검증 정확도 91.7%, PC·앱 52계정 100% 패리티)
- [x] 단독 앱(`android/`)에 종화 강화·영기재림·스킬 강화·종화/QP/수련장 파밍·FP/성정석 소환·스토리 자동 복귀 연결 완료
- [x] 저장소 4대 모듈 패키지 정리 (`laplace/`, `sheba/`, `trismegistus/`, `server/`, `android/`) 및 Laplace 앱 아이콘 적용
- [x] **v2:** `CampaignEnv` 강화학습 모델을 하네스와 앱에 적용 (242d → 42a, 캠페인 클리어율 18% → 56%)
- [ ] v2의 `RANK_UP(slot)`, `SUMMON_FP`/`SUMMON_SQ`를 실제로 묻기 (강화퀘 클리어 여부, FP 수 스캔이 먼저 필요)

## Phase 6: 하네스 마감 & UI/UX 폴리싱 *(진행 중)*
- [x] 스킬 최종 버튼 실전 확인, 긴 화면(2340×1080) 스킬 강화·재림·소환, 전투 배속 자동 켜기, 파티 유지 규칙
- [x] **플로팅 오버레이 버튼 & Laplace 앱 UI 디자인 개선** (5안, 라이트/다크, 애니메이션)
- [x] **돌 캐기:** 첫 클리어 보상이 남은 프리 퀘스트를 사과를 먹으며 도는 모드 (앱만)
- [x] **주간 미션 채우기, 막간·강화퀘:** 맞는 퀘스트를 스스로 찾아 도는 모드 (앱만)
- [x] **게임 데이터 받기:** 새 서번트와 퀘스트를 묶음으로 만들고 앱에서 버튼으로 받기
- [ ] 앱 직접 영기재림과 성정석 11회 소환 실전 확인, 강화퀘·막간 스캔
- [ ] 경량 `arm64-v8a` APK 정식 배포

## Phase 7: 이벤트 3턴클 FGA 스크립트 자동 생성 *(신규 정식 기능)*
- [ ] 1회 정찰 트라이(1~3웨이브 적 인식) → 공뻥 예장 등록 & 단계적 일반 예장 허용(0→1→2장…) + 최소 서번트(인연작 슬롯 확보) 3턴클 도출(`칼데아스+시바+라플라스`) → 실전 2~3판 검증 → FGA 배틀 스크립트 자동 출력·등록 (`docs/GOAL_AND_REQUIREMENTS.md` 41번)
