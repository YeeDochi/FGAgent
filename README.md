# FGAgent (Laplace)

FGO(Fate/Grand Order) 전투를 시뮬레이션하고, 강화학습·지도학습 모델이 실제 게임 화면을 보며 **전투·파티 편성·프렌드 선택·서번트 육성**까지 스스로 수행하는 프로젝트입니다.  
PC 하네스(ADB)뿐 아니라 PC·인터넷 연결 없이 스마트폰에서 단독 실행되는 **안드로이드 앱(Laplace)** 온디바이스 ONNX 추론까지 지원합니다.

**처음 왔다면**

- 프로젝트 목표·명명·개발 일지 → [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md)
- 전투·편성·육성 모델을 개발한다면 → [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)
- 화면 인식과 조작(하네스)을 개발한다면 → [`harness/README.md`](harness/README.md)
- 우선순위 남은 작업(TODO) → [`TODO.md`](TODO.md)
- 현재 상태와 다음 할 일 → [`HANDOFF.md`](HANDOFF.md)

## 시스템 구성 (4대 모듈)

| 모듈 | 역할 | 대표 모델 / 주요 파일 |
|---|---|---|
| **칼데아스 (CHALDEAS)** | FGO 전투 규칙·서번트 효과·메인 스토리 1,195+ 전투를 순수 Python+NumPy로 재현하는 시뮬레이터 | `simulator/`, `data/` |
| **라플라스 (LAPLACE)** | 매 턴 스킬·보구·커맨드 카드 선택을 결정하는 전투 모델 (및 단독 실행 안드로이드 앱 이름) | `models/fgo_sim_token_v1_best.onnx` (1,611d Attention), `laplace/token_policy.py`, `laplace/train.py`, `laplace/lookahead.py` |
| **시바 (SHEBA)** | 보유 계정으로 전투별 최적 파티와 프렌드 서포트를 평가·추천하는 편성/모의전 모델 | `models/deck_net.onnx` (`sheba_mlp_v2`, 445d MLP), `sheba/deck_net.py`, `sheba/deck_builder.py`, `sheba/sheba_token.py` |
| **트리스메기스투스 (TRISMEGISTUS)** | 현재 계정과 목표 전투를 보고 출전(`FIGHT`)·레벨업·스킬업·파밍을 결정하는 육성 모델 | `models/trismegistus_mlp_v1.onnx` (212d → 28a), `trismegistus/trismegistus.py`, `trismegistus/orchestrator.py` |
| **하네스 / 앱** | 화면 인식·조작, 계정 스캔, 스토리 자동 진행 및 파티 자동 편성 | `harness/` (PC ADB), `android/` (Laplace 앱, 휴대폰 단독 실행) |

```text
[PC 하네스 모드]
게임 화면 ⇄ harness/ ── HTTP(JSON) ──> server/bridge_server.py ──> 라플라스 ONNX (+ Lookahead) ──> 칼데아스(simulator/)
                     └── 시바(deck_net.onnx) · 트리스메기스투스(trismegistus_mlp_v1.onnx)

[안드로이드 단독 앱 모드 (Laplace)]
게임 화면 ⇄ 온디바이스 계정 스캔 → 시바 ONNX(프렌드·파티) → 트리스메기스투스 ONNX(육성 판단) → 라플라스 ONNX(전투)
```

## 현재 모델 및 성능 (2026-12-26)

| 항목 | 현재 기본 모델 / 수치 |
|---|---|
| **칼데아스 (시뮬레이터)** | NA 서번트 효과 **99.21%** (423명), JP **97.93%** (479명), 메인 스토리 1,195+ 전투 DB |
| **라플라스 (전투, 기본)** | `models/fgo_sim_token_v1_best.onnx` (1,611d Attention, 56행동) — 12종 스토리 보스 **33/60 (55.0%)**, 초반 스토리 Lv.1~55 100전투 **50.0%** (`v9` 46.0% 대비 +4%p), 안드로이드 온디바이스 패리티 **12/12 (100%)** (`max_diff 2.38e-7`) |
| **라플라스 (경량 338d)** | `models/fgo_sim_ppo_v9_best.onnx` (338d MLP, 653.8 KB, CPU < 0.1 ms) — 미학습 서번트 63명 50판 승률 **100%** |
| **시바 (편성·프렌드)** | `models/deck_net.onnx` (`sheba_mlp_v3` 보정, 445d MLP, 447 KB) — Spearman **0.903**, Pairwise **70.8%**, 2부 선택 파티 예상-실제 오차 **+18.9%p → +2.2%p**, PC-앱 패리티 **183/183** 통과 *(실험 모델: `models/sheba_token_v3.onnx` 9-토큰 Attention, 736 KB)* |
| **트리스메기스투스 (육성)** | `models/trismegistus_mlp_v1.onnx` (212d 슬롯 공유 MLP, 107 KB) — 검증 정확도 **91.7%**, 합법 행동률 **100%**, PC-앱 52개 계정 패리티 **100%** 일치 |
| **스토리 자동 편성** | 퀘스트 자동 인식 → 서포트 목록 스캔 → 시바 프렌드+파티 동시 선택(기존 파티 유지 히스테리시스 포함) → 파티 15 자동 배치 및 출격 |

측정 방법과 모델별 상세 비교는 [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)와 [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md)에 있습니다. 99.21%는 Atlas Academy 효과를 시뮬레이터로 불러온 비율이며, 실제 게임과 수치를 대조한 비율은 아닙니다.

## 설치

Windows PowerShell 기준이며 Python 3.13에서 확인했습니다.

```powershell
git clone https://github.com/YeeDochi/FGAgent.git
cd FGAgent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

## 실행

### 전투 모델 평가 (게임 없이 가능)

```powershell
# 미학습 서번트로 평가하고 리플레이 저장
.\.venv\Scripts\python.exe -m laplace.eval --pool atlas_na_unseen --episodes 50 --seed-start 100 --model models/fgo_sim_token_v1_best.zip
start ppo_replay.html

# 스토리 보스 12종 평가
.\.venv\Scripts\python.exe -m laplace.quest_eval --quest all_story --model models/fgo_sim_token_v1_best.zip
```

경량 338차원 모델을 쓰려면 `--model models/fgo_sim_ppo_v9_best.zip`으로 지정하세요.

### 실제 게임 연결 (PC 하네스)

```powershell
# 1. 브리지 서버 실행 (기본 추천 모델: 라플라스 token_v1)
.\.venv\Scripts\python.exe -m server.bridge_server --model models/fgo_sim_token_v1_best.onnx --lookahead --record-dir traces_live

# 2. 하네스 설정 (다른 터미널)
Copy-Item harness/config.example.json harness_config.json
.\.venv\Scripts\python.exe -m harness check            # 서버와 기기 확인
.\.venv\Scripts\python.exe -m harness plan             # 계획만 출력, 탭하지 않음
.\.venv\Scripts\python.exe -m harness run --execute    # 전투 1회
```

LLM 에이전트에서 쓰려면 `python -m harness.mcp_server`가 전투·편성·육성 판단(`next_growth_step`) 등을 MCP 도구로 제공합니다. `farm`, `story`, `menu`, `formation` 명령은 [`harness/README.md`](harness/README.md)를 보세요.

### 대시보드

```powershell
.\.venv\Scripts\python.exe -m server.dashboard    # http://127.0.0.1:8768
```

모델 교체, 하네스 시작·정지, 학습 차트, 최근 전투 화면을 한곳에서 봅니다. Windows는 `launch_fgagent.bat`, macOS는 `launch_fgagent.command`로 브리지·뷰어·대시보드를 한 번에 켤 수 있습니다.

| 포트 | 프로그램 |
|---|---|
| 8765 | `server/bridge_server.py` (모델 HTTP 브리지) |
| 8766 | `server/web_advisor.py` (전투 조언, 기록 보기, 덱 편성) |
| 8767 | `server/live_viewer.py` (하네스 실시간 인식 화면) |
| 8768 | `server/dashboard.py` (통합 대시보드) |

### 편성(시바)과 육성 판단(트리스메기스투스)

```powershell
# 지금 싸울지(FIGHT), 누구를 먼저 키울지 판단 (예시 계정)
.\.venv\Scripts\python.exe -m trismegistus.orchestrator --sample-roster --quest camelot_gawain

# 내 보유 서번트로 덱 찾기
.\.venv\Scripts\python.exe -m sheba.deck_builder --dump-roster-template my_roster.json
.\.venv\Scripts\python.exe -m sheba.deck_builder --roster my_roster.json --quest camelot_gawain

# 시바(DeckNet) / 트리스메기스투스 모델 학습 및 ONNX 내보내기
.\.venv\Scripts\python.exe -m sheba.deck_net --help
.\.venv\Scripts\python.exe -m trismegistus.trismegistus --help
```

### 전투 모델 학습 (라플라스)

```powershell
# 1,611차원 Attention 전투 모델 학습 예시
.\.venv\Scripts\python.exe -m laplace.train --pool atlas_na_train --rich-obs --timesteps 600000 --speed-clear --device cpu --save-prefix my_model --log-dir logs_my_model
```

사전 학습, 단계별 설정, GPU, ONNX 변환 및 배포 방법은 [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)에 있습니다.

## 폴더 구성

```text
FGAgent/
├── laplace/              라플라스 — 전투 모델 학습과 평가
│   ├── token_policy.py     1,611d Attention 정책 네트워크
│   ├── train.py            PPO 학습 (--resume, --rich-obs 지원)
│   ├── bc_pretrain.py      Lookahead 행동 복제 사전 학습
│   ├── lookahead.py        시뮬레이터 기반 턴 계획 비교
│   ├── rollout_search.py   후보 계획을 전투 끝까지 돌려 비교 (--to-the-end)
│   ├── grouped_vec_env.py  학습용 병렬 환경
│   ├── eval.py             서번트 풀 평가
│   ├── quest_eval.py       실제 퀘스트와 스토리 보스 평가
│   └── export_onnx.py      ONNX 변환과 검증
├── sheba/                시바 — 편성
│   ├── deck_builder.py     덱 탐색, 서포트 추천, 잠긴 스킬 처리
│   ├── deck_net.py         DeckNet(sheba_mlp_v2) 데이터 생성·학습·ONNX 내보내기
│   ├── sheba_token.py      9-토큰 Attention 실험 모델(sheba_token_v3)
│   ├── draft_env.py        드래프트/편성 환경
│   ├── scout_redeck.py     정찰한 적에 맞춰 덱을 다시 짜고 재도전
│   └── servant_lookup.py   이름과 별명으로 서번트 찾기
├── trismegistus/         트리스메기스투스 — 육성
│   ├── trismegistus.py     육성 의사결정 모델 학습·ONNX 내보내기
│   └── orchestrator.py     출전 또는 육성 판단 오케스트레이터
├── server/               서버와 화면
│   ├── bridge_server.py    모델 서버 (HTTP)
│   ├── advisor.py          명령줄 전투 조언
│   ├── web_advisor.py      웹 조언, 덱 편성
│   ├── dashboard.py        통합 대시보드
│   └── live_viewer.py      실시간 인식 화면
├── simulator/            칼데아스 — 전투 엔진, 공식, 서번트 파서, 스토리 보스
├── env/fgo_sim_env.py    강화학습 환경 (338d / 1,611d 관측, 56행동)
├── harness/              화면 인식, 기기 조작, 스토리 자동 편성, MCP 서버, 모바일 UI
├── android/              Laplace Android 앱 (FGA 기반, 빌드 방법은 android/README.md)
├── scripts/              데이터 수집·앱 자료 내보내기
├── data/                 Atlas Academy 서번트·예장·메인 스토리 전투 DB
├── models/               지금 쓰는 모델 (.zip, .pt, .onnx), 이전 모델은 models/archive/
├── tests/                단위·패리티 테스트
└── docs/                 목표·요구사항, 모델 개발 가이드, 브리지 API 명세
```

`env/fgo_env.py`와 `colab_train.ipynb`는 초기 MVP용이며 새 기능은 넣지 않습니다.

## 안전 규칙

상점 구매, 서번트·예장 매각, 성배·전승결정 사용, 전투 패배 시 컨티뉴는 하네스와 앱 모두에서 영구 차단됩니다.

성정석도 쓰지 않습니다. **예외는 소환 하나뿐**이고, 설정에서 직접 켰을 때만 씁니다(기본 꺼짐). AP 회복이나 부활에는 어떤 설정으로도 쓰지 않습니다.

## 문서

| 문서 | 내용 |
|---|---|
| [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md) | 프로젝트 목표, 4대 모듈 명명, 에이전트 간 협업 기록 |
| [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md) | 모델 학습, 텐서 규격, 벤치마크, 배포, 구조 제안 |
| [`docs/FGA_BRIDGE_API.md`](docs/FGA_BRIDGE_API.md) | 브리지 요청과 응답 형식 |
| [`harness/README.md`](harness/README.md) | 하네스 설정과 명령 |
| [`simulator/README.md`](simulator/README.md) | 시뮬레이터 API |
| [`simulator/docs/KNOWN_GAPS.md`](simulator/docs/KNOWN_GAPS.md) | 아직 구현되지 않은 게임 규칙 |
| [`TODO.md`](TODO.md) | 우선순위별 남은 작업 목록 (모델·하네스·UI·배포) |
| [`HANDOFF.md`](HANDOFF.md) | 현재 상태와 다음 세션 인수인계 요약 |
| [`ROADMAP.md`](ROADMAP.md) | Phase 1~6 전체 개발 로드맵 |

## 라이선스 및 출처

- **`android/` (Laplace 안드로이드 앱):** [Fate/Grand Automata (FGA)](https://github.com/Fate-Grand-Automata/FGA)를 기반으로 제작되었습니다. 원저작자 저작권 표시 및 MIT 라이선스 전문은 [`android/LICENSE`](android/LICENSE)에 포함되어 있습니다.
- **게임 데이터 (`data/`):** [Atlas Academy](https://atlasacademy.io/) 공개 API 데이터를 사용합니다.

