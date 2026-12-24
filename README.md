# FGAgent

FGO(Fate/Grand Order) 전투를 시뮬레이션하고, 강화학습으로 배운 모델이 실제 게임 화면을 보며 플레이하는 프로젝트입니다. 덱 추천, 육성 판단, 주회와 스토리 진행까지 다룹니다.

**처음 왔다면**

- 전투 모델을 개발한다면 → [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)
- 화면 인식과 조작을 개발한다면 → [`harness/README.md`](harness/README.md)
- 현재 상태와 다음 할 일 → [`HANDOFF.md`](HANDOFF.md)

## 구조

| 층 | 하는 일 | 주요 파일 |
|---|---|---|
| 1. 시뮬레이터 | FGO 전투 규칙을 순수 Python과 NumPy로 재현 | `simulator/` |
| 2. 전투 모델 | 시뮬레이터에서 학습한 정책(PPO)과 턴 계획(Lookahead) | `env/`, `train.py`, `bc_pretrain.py`, `lookahead.py` |
| 3. 전략과 덱 | 덱 편성, 서포트 추천, 지금 싸울지 육성할지 판단 | `orchestrator.py`, `deck_builder.py`, `scout_redeck.py` |
| 4. 하네스 | ADB로 화면을 읽고 탭. 전투, 주회, 스토리, 메뉴 이동 | `harness/` |

```text
게임 화면 ⇄ harness/ ── HTTP(JSON) ──> bridge_server.py ──> ONNX 정책 + Lookahead ──> simulator/
                                        /v1/decide  /v1/recommend-support  /v1/reload
```

모델과 하네스는 브리지 서버로만 연결됩니다. 그래서 하네스를 멈추지 않고 모델을 바꿀 수 있습니다.

## 현재 성능 (2026-12-25)

| 항목 | 값 |
|---|---|
| 시뮬레이터가 읽는 서번트 효과 | NA **99.21%** (423명), JP **97.93%** (479명) |
| 전투 모델 v8, 미학습 서번트 63명 | 50판 승률 **100%**, 평균 **8.76턴** (처음 기록은 8.90턴) |
| 지금 배포 중인 v9 | v8과 같은 수준 (1,000판 비교에서 차이가 오차 범위 안) |
| 전투 모델 v8, 스토리 보스 12종 | 평균 승률 **1.9%** (예장 없는 기본 파티, Lookahead 없음). 다음 핵심 과제 |
| 모델 크기와 속도 | 653.8 KB, CPU 추론 0.1 ms 미만 |
| 테스트 | 1,700개 이상 |

측정 방법과 모델별 비교는 [모델 개발 가이드의 벤치마크](docs/MODEL_DEV_GUIDE.md#4-표준-벤치마크)에 있습니다. 99.21%는 효과를 불러온다는 뜻이며, 실제 게임과 수치를 대조한 비율은 아닙니다.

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
# 미학습 서번트로 랜덤과 비교하고 리플레이 저장
.\.venv\Scripts\python.exe eval.py --pool atlas_na_unseen --episodes 50 --seed-start 100 --model models/fgo_sim_ppo_v5_best.zip
start ppo_replay.html

# 스토리 보스 12종
.\.venv\Scripts\python.exe quest_eval.py --quest all_story --model models/fgo_sim_ppo_v5_best.zip
```

v8과 v9는 아직 `.onnx`만 저장소에 있고 이 두 스크립트는 `.zip`만 읽으므로 예시는 v5입니다. `models/fgo_sim_ppo_v9_best.zip`을 받았다면 그것으로 바꾸세요.

### 실제 게임 연결

```powershell
# 1. 브리지 서버. --model이 없으면 v5를 쓰므로 직접 지정
.\.venv\Scripts\python.exe bridge_server.py --model models/fgo_sim_ppo_v9_best.onnx --lookahead --record-dir traces_live

# 2. 하네스 설정 (다른 터미널). 파티와 적 구성을 수정
Copy-Item harness/config.example.json harness_config.json
.\.venv\Scripts\python.exe -m harness check            # 서버와 기기 확인
.\.venv\Scripts\python.exe -m harness plan             # 계획만 출력, 탭하지 않음
.\.venv\Scripts\python.exe -m harness run --execute    # 전투 1회
```

LLM 에이전트에서 쓰려면 `python -m harness.mcp_server`가 같은 기능을 MCP 도구로 제공합니다. `farm`, `story`, `menu`, `formation` 명령은 [`harness/README.md`](harness/README.md)를 보세요.

### 대시보드

```powershell
.\.venv\Scripts\python.exe dashboard.py    # http://127.0.0.1:8768
```

모델 교체, 하네스 시작과 정지, 학습 차트 6개, 최근 전투 화면을 한곳에서 봅니다. `launch_fgagent.bat`은 브리지, 실시간 뷰어, 대시보드를 한 번에 켭니다. 이 파일에는 설치 경로가 고정되어 있으니 다른 PC에서는 고쳐서 쓰고, 켠 뒤 대시보드에서 모델을 v9로 바꾸세요.

| 포트 | 프로그램 |
|---|---|
| 8765 | `bridge_server.py` |
| 8766 | `web_advisor.py`: 전투 조언, 기록 보기, 덱 편성 |
| 8767 | `live_viewer.py`: 하네스가 인식한 화면 |
| 8768 | `dashboard.py` |

### 덱과 육성 판단

```powershell
# 지금 싸울지(FIGHT), 누구를 먼저 키울지(FARM_AND_LEVEL). 예시 계정으로 실행
.\.venv\Scripts\python.exe orchestrator.py --sample-roster --quest camelot_gawain

# 내 보유 서번트로 덱 찾기
.\.venv\Scripts\python.exe deck_builder.py --dump-roster-template my_roster.json
.\.venv\Scripts\python.exe deck_builder.py --roster my_roster.json --quest camelot_gawain
```

### 학습

```powershell
.\.venv\Scripts\python.exe train.py --pool atlas_na_train --timesteps 600000 --speed-clear --device cpu --save-prefix my_model --log-dir logs_my_model
```

사전 학습, 단계별 설정, GPU, 배포 방법은 [모델 개발 가이드](docs/MODEL_DEV_GUIDE.md)에 있습니다.

## 폴더 구성

```text
FGAgent/
├── simulator/            전투 엔진, 공식, 서번트 파서, 스토리 보스 12종
├── env/fgo_sim_env.py    강화학습 환경 (관측 338, 행동 56)
├── train.py              PPO 학습, --resume으로 이어서 학습
├── bc_pretrain.py        Lookahead 행동 복제로 사전 학습
├── lookahead.py          시뮬레이터로 턴 계획 비교
├── eval.py               서번트 풀 평가
├── quest_eval.py         실제 퀘스트와 스토리 보스 평가
├── export_onnx.py        ONNX 변환과 검증
├── bridge_server.py      모델 서버 (HTTP)
├── advisor.py            명령줄 전투 조언
├── orchestrator.py       출전 또는 육성 판단
├── deck_builder.py       덱 탐색, 서포트 추천
├── scout_redeck.py       정찰한 적에 맞춰 덱을 다시 짜고 재도전
├── harness/              화면 인식과 기기 조작
├── dashboard.py          통합 대시보드
├── live_viewer.py        실시간 인식 화면
├── web_advisor.py        웹 조언, 덱 편성
├── data/                 Atlas Academy 서번트와 퀘스트 데이터
├── models/               학습한 모델 (.zip, .onnx)
├── tests/                테스트
└── docs/                 모델 개발 가이드, 브리지 API 명세
```

`env/fgo_env.py`와 `colab_train.ipynb`는 초기 MVP용이며 새 기능은 넣지 않습니다.

## 문서

| 문서 | 내용 |
|---|---|
| [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md) | 모델 학습, 텐서 규격, 벤치마크, 배포, 구조 제안 |
| [`docs/FGA_BRIDGE_API.md`](docs/FGA_BRIDGE_API.md) | 브리지 요청과 응답 형식 |
| [`harness/README.md`](harness/README.md) | 하네스 설정과 명령 |
| [`simulator/README.md`](simulator/README.md) | 시뮬레이터 API |
| [`simulator/docs/KNOWN_GAPS.md`](simulator/docs/KNOWN_GAPS.md) | 아직 구현되지 않은 게임 규칙 |
| [`HANDOFF.md`](HANDOFF.md) | 현재 상태와 다음 할 일 |
| [`ROADMAP.md`](ROADMAP.md) | 초기 단계별 계획 |
