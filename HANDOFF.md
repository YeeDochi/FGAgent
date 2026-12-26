# FGAgent 핸드오프

다음 작업을 시작할 때 이 문서를 먼저 읽으세요. 2026-12-25 기준이며, 수치는 코드와 대조하거나 다시 측정했습니다.

- 저장소: https://github.com/YeeDochi/FGAgent (`main`)
- 처음 왔다면: [`README.md`](README.md)
- 모델 담당: [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)
- 하네스 담당: [`harness/README.md`](harness/README.md)

**목표: 새 계정에서 메인 스토리를 0부터 혼자 밀기.** 전투뿐 아니라 파티 짜기, 서포트, 누구를 키울지까지 AI가 정합니다. 파티는 고정하지 않고,
전투 모델은 시뮬레이터 없이도 화면에서 읽은 값만으로 돌아가야 합니다. 정해진 스토리 전투는 전부 DB로 저장해 둘 계획입니다.
사용자가 정한 요구사항은 [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md), 작업 목록은 [`harness/ROADMAP.md`](harness/ROADMAP.md)의 6번에 있습니다. 모델 쪽에는 마신주와 비스트 클래스 지원이 먼저 필요합니다.

## 1. 역할 분담

| 담당 | 고치는 곳 |
|---|---|
| **모델** (새 협업자) | `env/`, `laplace/train.py`, `laplace/bc_pretrain.py`, `laplace/lookahead.py`, `laplace/export_onnx.py`, `laplace/eval.py`, `laplace/quest_eval.py`, `sheba/deck_net.py` |
| **하네스와 도구 호출** (사용자) | `harness/`, `server/dashboard.py`, `server/live_viewer.py` |
| **함께 상의** | `server/bridge_server.py`, `server/advisor.py`, `simulator/`, 338차원 관측과 56개 행동 규격 |

모델은 `.onnx` 파일과 `POST /v1/reload`로만 전달합니다. 입력은 `obs[1, 338]`과 `action_mask[1, 56]`, 출력은 `masked_logits[1, 56]`입니다.

## 2. 지금 바로 처리할 것

1. **v8, v9 `.zip`과 새 파일을 커밋해야 합니다.** 저장소에는 `.onnx`만 있어서, 클론한 사람은 v8이나 v9에서 이어서 학습할 수 없습니다.
   - 아직 git에 없는 파일: `models/archive/fgo_sim_ppo_v8_best.zip`, `models/fgo_sim_ppo_v9_best.zip`, v6·v7 체크포인트, `models/archive/fgo_sim_bc_v7.zip`, `data/bc_demos_v7.npz`, `sheba/deck_net.py`, `tests/test_deck_net.py`, `harness/tools.py`, `harness/mcp_server.py`, `docs/MODEL_DEV_GUIDE.md`
2. **기본 모델은 v9입니다.** `--model` 없이 켠 브리지, 덱 탐색, 육성 판단이 모두 `server.advisor.DEFAULT_MODEL`(`models/fgo_sim_ppo_v9_best.onnx`)을 씁니다. 이전 모델은 `models/archive/`에 있습니다.
3. **도구 호출 층은 막 들어왔습니다.** `harness/tools.py`와 `harness/mcp_server.py`는 아직 커밋되지 않았고, 이 문서를 쓰는 시점에 전용 테스트가 없습니다.

## 3. 현재 상태

### 시뮬레이터 (Pass 8)

- 서번트 효과를 읽는 비율: **NA 99.21%** (423명, 46건 빠짐), **JP 97.93%** (479명, 150건 빠짐). 불러온 비율이며 실제 게임과 수치를 대조한 것은 아닙니다. 다시 세려면 `python -m simulator.audit`를 실행하세요.
- 스토리 보스 12종 (`simulator/story_quests.py`): 6장 가웨인(햇빛 필드)과 사자왕, 7장 티아마트, 로스트벨트 1~6장. 케르눈노스는 저주 5겹과 브레이크 게이지 3개까지 구현했습니다. `lb1_ivan`과 `lb3_qsh`는 오더 체인지가 금지됩니다.
- 진궁의 아군 희생 보구, 오베론의 보구 위력 강화, 무작위·선택 분기, 개념예장 21종을 지원합니다.
- 웨이브를 끝내는 데 쓴 카드 수(`TurnResult.cards_executed`)를 기록합니다. 보상과 Lookahead가 1장 클리어를 우대할 때 씁니다.
- 남은 규칙: [`KNOWN_GAPS.md`](simulator/docs/KNOWN_GAPS.md), 다음 순서: [`NEXT_FIDELITY_AUDIT.md`](simulator/docs/NEXT_FIDELITY_AUDIT.md)

### 전투 모델

| 모델 | 미학습 63명, 50판 | 같은 조건, 300판 | 스토리 보스 12종 | 상태 |
|---|---|---|---|---|
| v7 | 100% / 9.00턴 / 30.69 | 99.3% / 8.90턴 / 30.69 | - | ONNX 있음 |
| v8 | 100% / 8.76턴 / 30.88 | 99.3% / 8.69턴 / 31.10 | 1.9% | ONNX 있음 |
| **v9** | **100% / 8.88턴 / 31.20** | **99.0% / 8.77턴 / 30.85** | **1.4%** | **배포 중** |

순서는 승률, 평균 턴, 평균 보상입니다. v8이 처음 기록한 값은 100% / 8.90턴 / 30.85였고, 위 표는 Pass 8 시뮬레이터에서 다시 잰 값입니다. 스토리 보스는 예장 없는 기본 파티로 Lookahead 없이 쟀습니다.

- **v8과 v9는 사실상 같은 성능입니다.** v9 커밋의 "역대 최고"는 50판 결과입니다. 다른 시드로 1,000판을 짝지어 비교하면 보상 차이가 +0.14 ± 0.32로, 우열을 가릴 수 없습니다. 같은 설정으로 더 학습하기보다 구조나 관측을 바꾸는 쪽을 추천합니다.
- **학습**: Lookahead 행동 복제(`laplace/bc_pretrain.py`, 가치망 포함) → 1/2/3딜러 주회 → 스토리 보스를 섞은 일반화. `laplace/train.py --resume`으로 단계를 잇습니다.
- **진단**: 학습 중에 ELO형 점수, 정책·가치 손실, 엔트로피, KL, explained variance를 기록합니다.
- **Lookahead** (`laplace/lookahead.py`): 후보 계획을 시뮬레이터에서 비교합니다. 우리 공격은 최저 난수 0.90배로 계산해 확실한 클리어만 인정하고, 크리티컬 스타의 가치와 카드 순서까지 봅니다. 아르퀘이드 + 더블 코얀스카야 3턴 클리어를 v5, v8, v9에서 모두 통과합니다.

### 전략과 덱

| 기능 | 파일 |
|---|---|
| 출전(`FIGHT`)과 육성(`FARM_AND_LEVEL`) 판단, 서번트별 육성 효과 비교 | `trismegistus/orchestrator.py` |
| 보유 서번트와 예장으로 덱 탐색 | `sheba/deck_builder.py` |
| 파티에 맞는 프렌드 서포트 추천 | `POST /v1/recommend-support` |
| 정찰 후 덱을 다시 짜서 재도전 | `sheba/scout_redeck.py` |
| 전투 없이 덱을 먼저 거르는 신경망 (개발 중, 학습된 모델 없음) | `sheba/deck_net.py` |

모두 `roster.json` 한 형식을 씁니다. 결과는 "우리 전투 모델이 얼마나 이기는가"이므로, 모델이 바뀌면 판단도 달라집니다.

### 하네스

| 기능 | 파일 |
|---|---|
| 전투 화면 숫자 인식: HP, NP, 적 HP, 웨이브, 스타. 한국 서버 화면용, 약 6 ms | `battle_ocr.py` |
| 작은 카드 5장의 색과 주인 인식. 샘플 95/95, 약 6 ms. 기본은 꺼짐 (`mini_card_peek`) | `vision.py`, `state.py` |
| 파티 확인 화면을 두 번 찍어 스킬, 보구, 어펜드 레벨 읽기 | `party_reader.py` |
| 읽은 서번트를 `roster.json`에 저장 | `roster_scanner.py` |
| 주회와 스토리 진행. 스토리의 `[추천]` 탭이 있는 11칸 서포트 화면 지원 | `navigator.py` |
| 전투 밖 메뉴 이동, 파티와 마술예장 전환 | `menus.py`, `formation.py` |
| 모르는 화면을 `unknown_screens/`에 저장 | `navigator.py` |
| LLM이 쓸 도구 29개와 MCP 서버. 기본은 탭하지 않는 연습 모드 | `tools.py`, `mcp_server.py` |
| 로그 단계 `quiet`, `normal`, `verbose`와 `--json-log` | `logging_fmt.py` |

인식 속도와 95/95는 커밋에 기록된 값이며 이번에 다시 재지 않았습니다. `menus.py`와 `formation.py`는 화면을 확인하지 않고 정해진 위치를 누릅니다. 좌표는 한국 서버 1920x1080 화면에서 확인했습니다.

### 모니터링

| 포트 | 프로그램 | 내용 |
|---|---|---|
| 8765 | `server/bridge_server.py` | 모델 서버 |
| 8766 | `server/web_advisor.py` | 전투 조언, 기록 보기, 덱 편성, 스토리 보스와 육성 계획 |
| 8767 | `server/live_viewer.py` | 하네스가 인식한 화면 |
| 8768 | `server/dashboard.py` | 모델 교체, 하네스 시작과 정지, 학습 차트 6개 |

`launch_fgagent.bat`은 8765, 8767, 8768을 한 번에 켭니다. 바탕 화면의 `FGAgent 대시보드` 바로가기로도 열 수 있습니다. 설치 경로가 파일 안에 고정되어 있습니다.

### 테스트

`pytest` 1,805개를 수집하며, 나누어 실행한 결과 실패는 없었습니다(2개는 건너뜀).

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

`tests/test_lookahead.py`는 `models/archive/`의 v5로 돌아갑니다. 49개 중 v8은 3개, v9는 9개가 실패합니다. 대부분은 정책이 스킬을 낭비한다는 테스트의 전제가 새 모델에 맞지 않기 때문이고, v9의 1건은 플래너가 쉬운 웨이브에서 스킬을 하나 더 쓰는 실제 문제입니다. 자세한 내용은 [가이드](docs/MODEL_DEV_GUIDE.md#lookahead-회귀-테스트)에 있습니다.

## 4. 실행 환경

- Windows PowerShell 5.1, Python 3.13.15, `.venv`
- Ryzen 5 7500F, RTX 5060 8 GB. **PyTorch는 CPU 빌드**(2.16.0)이므로 GPU를 쓰려면 [CUDA 빌드로 바꿔야](docs/MODEL_DEV_GUIDE.md#gpu-사용) 합니다.
- 기본 MLP는 600,000스텝 학습에 CPU로 약 11분 걸립니다.

```powershell
# 실제 게임 연결
.\.venv\Scripts\python.exe -m server.bridge_server --model models/fgo_sim_ppo_v9_best.onnx --lookahead --record-dir traces_live
.\.venv\Scripts\python.exe -m harness check
.\.venv\Scripts\python.exe -m harness farm --runs 1 --execute --save-frames debug_run2

# LLM 도구 서버 (MCP, stdio). --execute가 없으면 화면만 봄
.\.venv\Scripts\python.exe -m harness.mcp_server --config harness_config.json

# 표준 평가
.\.venv\Scripts\python.exe -m laplace.eval --pool atlas_na_unseen --episodes 300 --seed-start 100 --model models/archive/fgo_sim_ppo_v8_best.zip
.\.venv\Scripts\python.exe -m laplace.quest_eval --quest all_story --episodes 30 --model models/archive/fgo_sim_ppo_v8_best.zip
```

## 5. 설계 원칙

- `simulator/`에는 Python과 NumPy만 씁니다. `gymnasium`과 `torch`를 넣지 않습니다.
- 하네스는 읽지 못한 값을 추측하지 않고 `None`으로 둡니다. 성정석과 영주는 쓰지 않습니다. 예외로 성정석은 설정에서 직접 켰을 때 소환에만 씁니다(기본 꺼짐).
- 338차원 관측이나 56개 행동을 바꾸면 이전 모델이 모두 호환되지 않습니다. 바꾸기 전에 상의하세요.
- `env/fgo_env.py`와 `colab_train.ipynb`는 초기 버전입니다. 새 기능은 `env/fgo_sim_env.py`에 넣습니다.
- `harness_config.json`, `roster.json`, `traces_live/`, `debug_*`, `unknown_screens/`, 리플레이 HTML은 개인 정보나 재생성 가능한 결과라 커밋하지 않습니다.

## 6. 다음 작업

**모델**

1. 338차원 그대로 토큰 Self-Attention 정책을 학습해 v8, v9와 비교
2. 관측에 브레이크 게이지, 적 클래스, 100%를 넘는 NP, 보스 기믹 추가
3. Lookahead의 고정 점수를 학습한 가치망으로 교체하고 전문가 반복
4. `sheba/deck_net.py` 학습과 검증

**하네스와 도구 호출**

1. `harness/tools.py`와 `harness/mcp_server.py`의 테스트와 실제 기기 확인
2. `menus.py`와 `formation.py`의 추정 좌표를 실제 화면으로 확인

**공통**

1. `tests/test_lookahead.py`를 최신 모델로 돌아가게 고치고, v5를 전제로 한 테스트 정리
2. 기본 모델 목록을 최신 번호를 자동으로 고르는 방식으로 통일 (`deck_net.default_policy`가 이미 그렇게 함)
3. 시뮬레이터에 남은 발동형 효과 16건 구현
