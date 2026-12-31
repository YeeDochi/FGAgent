# FGAgent (Laplace) 핸드오프

> **요구사항은 [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md)가 기준입니다.** 이 문서는 구조 요약입니다.

새 세션이나 새 협업자가 작업을 이어받을 때 가장 먼저 읽는 요약 문서입니다. (기준일: **2026-12-27**, `harness/` 부분은 2026-12-30)

- 저장소: https://github.com/YeeDochi/Laplace (`main`)
- 프로젝트 개요: [`README.md`](README.md)
- 우선순위 작업 목록: [`TODO.md`](TODO.md)
- 전체 로드맵: [`ROADMAP.md`](ROADMAP.md)
- 에이전트 간 상세 개발 기록(1~43번): [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md)
- 모델 개발 가이드: [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)
- 앱 데이터 만들기와 검사: [`harness/README.md`](harness/README.md)

**목표: 새 계정에서 메인 스토리를 0부터 혼자 밀기.** 전투(라플라스), 편성·프렌드(시바), 육성·파밍·소환(트리스메기스투스)을 **PC·인터넷 없는 단독 안드로이드 앱(`android/`, 앱 이름 Laplace)**에서 온디바이스 ONNX로 실행합니다. 인터넷은 새 게임 데이터를 확인하고 받을 때만 씁니다([`docs/GAME_UPDATE.md`](docs/GAME_UPDATE.md)). **한국 서버 전용**이고, 일본 서버는 맨 나중입니다.

---

## 1. 저장소 구조 (4대 모듈)

| 폴더 | 담당 모듈 | 핵심 역할 |
|---|---|---|
| `simulator/` | **칼데아스 (CHALDEAS)** | 순수 Python+NumPy FGO 전투 엔진, NA 99.21% / JP 97.93%, 메인 스토리 1,195+ 전투 |
| `laplace/` | **라플라스 (LAPLACE)** | 전투 RL 모델 (`token_policy.py`, `train.py`, `bc_pretrain.py`, `lookahead.py`, `eval.py`, `quest_eval.py`, `export_onnx.py`) |
| `sheba/` | **시바 (SHEBA)** | 편성·프렌드 모델 (`deck_builder.py`, `deck_net.py`, `sheba_token.py`, `draft_env.py`, `scout_redeck.py`, `servant_lookup.py`) |
| `trismegistus/` | **트리스메기스투스 (TRISMEGISTUS)** | 육성 모델·오케스트레이터 (`trismegistus.py`, `orchestrator.py`) |
| `server/` | **서버·도구** | `bridge_server.py`, `advisor.py`, `dashboard.py`, `web_advisor.py` |
| `harness/` | **앱의 데이터와 검사** | 앱 데이터 만들기(`game_data`), 앱의 기록 검사(`checks/`), PC↔앱 패리티 생성(`port_decks`, `port_growth`). 게임을 조작하던 PC 하네스는 2026-12-30에 지움 |
| `android/` | **Laplace 단독 앱 (하네스)** | FGA(MIT 라이선스, `android/LICENSE`) 기반 온디바이스 앱. *(옆 폴더 `../FGA`는 구 백업이므로 수정 금지)* |
| `data/` | **게임 DB** | Atlas Academy 서번트·예장·스토리 DB + `servant_rankup_mats.json` (421명 재료, 258명 강화퀘 전/후) |
| `models/` | **현역 모델** | 배포 중인 5개 모델(10파일). 구버전 41개는 `models/archive/`에 보관 |

---

## 2. 현재 현역 모델 현황

| 모듈 | 파일 (`models/`) | 규격 | 현재 성능 & 상태 |
|---|---|---|---|
| **라플라스 (기본)** | `fgo_sim_token_v1_best.onnx` (`.zip`) | 1,611d Attention → 56a | 12종 보스 33/60 (55.0%), 초반 Lv.1~55 50.0%, 안드로이드 온디바이스 12/12 (100%) 패리티 |
| **라플라스 (경량)** | `fgo_sim_ppo_v9_best.onnx` (`.zip`) | 338d MLP → 56a | 미학습 63명 100%, CPU < 0.1 ms (`server.advisor.DEFAULT_MODEL`) |
| **시바 (기본)** | `deck_net.onnx` (`.pt`) | 445d MLP → `[win, score]` | `sheba_mlp_v5`. 처음 보는 계정 1,000개(학습에서 뺀 스토리 전투)에서 고른 파티의 실제 승률 **85.1%** (이전 v4 83.2%), 2부 **72.7%** (69.7%), 승률 MSE **0.031** (0.046). 앱 Gradle 패리티는 다시 돌려야 함 |
| **시바 (실험)** | `sheba_token_v3.onnx` (`.pt`) | 9-토큰 Attention → 3출력 | 736 KB, 예상 턴 수 포함. 2부 프렌드 비교 쌍 학습 대기 |
| **트리스메기스투스** | `trismegistus_mlp_v2.onnx` (`.pt`) | 242d 슬롯 공유 MLP → 42a | 224 KB, 캠페인 클리어율 **56%** (v1 18%, 강화퀘·소환은 앱이 아직 묻지 않음), 앱 패리티 52개 계정 (`GrowthParityTest`) |

---

## 3. 실전 연동 완료 상태

- **스토리 자동 돌파:** 후유키 끝까지(흑화 세이버 1턴 클리어) + 오를레앙 6절까지 앱 단독 연속 돌파 검증 완료.
- **패배 → 육성 자율 루프:** 패배 시 철수 → 종화 강화·영기재림·스킬 강화·종화/QP/클래스별 수련장 파밍·FP/성정석 소환(`ratePickups`) → 스토리 자동 복귀까지 앱에서 연결 완료.
- **테스트 기준선:** 전체 `pytest` **1,970 passed, 14 skipped, 0 failed** (2026-12-30. 전에는 3,051. 게임을 조작하던 PC 하네스를 지우면서 그 시험도 지워 줄었음. 건너뛴 것은 이 PC에 자료가 없는 시험), Android Gradle `DeckParityTest` **183 passed**, `GrowthParityTest` **57 passed**.
- **코랩 GPU 학습:** [`colab_train.ipynb`](colab_train.ipynb) 최신화 + `googlecolab/colab-mcp` 등록 완료 (로컬 PC 부하 없이 클라우드 GPU 학습 가능).

---

## 4. 다음 우선순위 (상세는 [`TODO.md`](TODO.md))

1. **트리스메기스투스 v2:** `CampaignEnv` 강화학습 + `RANK_UP(slot)` + `SUMMON_FP`/`SUMMON_SQ`
2. **라플라스 `token_v2`:** `colab-mcp`로 Colab GPU 장기 PPO 학습 (2부 보스 돌파력)
3. **시바:** 라플라스가 바뀌면 `docs/GAME_UPDATE.md`의 순서로 다시 학습
4. **하네스 잔여 실전 확인 & UI/UX 개선:** 스킬 최종 버튼·긴 화면·강화퀘 스캔 마감 후, 플로팅 오버레이 버튼 & Laplace 앱 UI 디자인 개선

---

## 5. 지켜야 할 안전·운영 규칙

- **영구 차단:** 성정석 임의 소비(명시적 허락 없는 소환 포함), 상점 구매, 서번트·예장 매각, 성배·전승결정 사용, 전투 패배 시 성정석·영주 컨티뉴. 영맥석 컨티뉴는 사용자가 켠 개수까지만(기본 꺼짐).
- **git 제외:** 실제 계정 캡처(`harness/assets/samples`, `android/scripts/src/test/resources/{account,menus,battle-hud}`), 개인 파일(`harness_config.json`, `roster.json`, `logs*/`, `*_replay*.html`).
- **패리티 유지:** `sheba/deck_builder.py`, `sheba/deck_net.py`, `trismegistus/`, `models/deck_net.onnx` 수정 후에는 `python -m harness.port_decks` / `python -m harness.port_growth` 실행 및 `android/` Gradle 패리티 테스트 통과 필수.
