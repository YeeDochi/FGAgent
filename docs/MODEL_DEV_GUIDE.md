# 모델 개발 가이드

FGAgent의 **전투 모델**을 개발하는 사람을 위한 문서입니다. 화면 인식과 탭을 맡는 하네스는 안드로이드 앱(`android/`)이고, 읽거나 고칠 필요가 없습니다. 하네스와 모델의 규약은 [`HARNESS_MODEL_CONTRACT.md`](HARNESS_MODEL_CONTRACT.md)에 있고, 이 문서는 모델 쪽의 텐서 규격입니다.

```text
학습 (laplace.train, laplace.bc_pretrain) → .zip → laplace.export_onnx → .onnx → 앱의 설정에서 모델 파일로 고르기 → 앱
                                                                            └→ POST /v1/reload → 실행 중인 브리지 (PC에서 시험할 때)
```

2026-12-25에 코드와 대조하고 직접 실행해 확인했습니다. 코드와 문서가 다르면 `env/fgo_sim_env.py`가 맞습니다.

## 먼저 알아둘 것

1. **일반 전투는 거의 포화 상태이고, 스토리 보스는 거의 못 이깁니다.** v8은 미학습 서번트 벤치마크에서 승률 100%(300판에서는 99.3%)지만, 스토리 보스 12종 평균 승률은 **1.9%** 입니다([표](#스토리-보스-12종)). 개선 여지는 보스전에 있습니다.
2. **`--model`을 항상 직접 지정하세요.** 지정하지 않으면 v9를 씁니다([표](#기본-모델)).
3. **v8과 v9의 `.zip`은 아직 git에 없습니다.** 저장소에는 `.onnx`만 있습니다. ONNX로는 이어서 학습할 수 없으므로 `models/archive/fgo_sim_ppo_v8_best.zip`을 따로 받으세요. `models/fgo_sim_ppo_v9_best.zip`, v6과 v7의 `.zip`, `data/bc_demos_v7.npz`, `sheba/deck_net.py`도 마찬가지입니다.
4. **동시에 학습할 때는 `--log-dir`과 `--save-prefix`를 나누세요.** 기본값이 같으면 서로의 로그와 체크포인트를 덮어씁니다.

## 1. 빠른 시작

모든 명령은 저장소 루트에서 PowerShell로 실행합니다. 확인한 환경은 Python 3.13, torch 2.16.0, SB3와 sb3-contrib 2.9.2입니다.

```powershell
git clone https://github.com/YeeDochi/FGAgent.git
cd FGAgent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

학습, 평가, 변환, 배포의 전체 흐름입니다.

```powershell
# 1) v8에서 이어서 학습
.\.venv\Scripts\python.exe -m laplace.train --resume models/archive/fgo_sim_ppo_v8_best.zip --pool atlas_na_train --timesteps 600000 --n-envs 8 --story-boss-prob 0.15 --meta-prob 0.35 --farming-prob 0.45 --break-bar-prob 0.4 --append-prob 0.7 --ce-prob 0.9 --field-prob 0.3 --speed-clear --lr 7e-5 --device cpu --save-prefix fgo_sim_ppo_v10 --log-dir logs_v10

# 2) 미학습 서번트 63명으로 평가
.\.venv\Scripts\python.exe -m laplace.eval --env sim --pool atlas_na_unseen --episodes 50 --seed-start 100 --model models/fgo_sim_ppo_v10_best.zip

# 3) ONNX로 변환. PyTorch와 행동이 같은지도 검사
.\.venv\Scripts\python.exe -m laplace.export_onnx --model models/fgo_sim_ppo_v10_best.zip --out models/fgo_sim_ppo_v10_best.onnx

# 4) 실행 중인 브리지의 모델 교체 (PC에서 시험할 때). 앱의 모델은 바뀌지 않음
Invoke-RestMethod -Method Post http://127.0.0.1:8765/v1/reload -ContentType application/json -Body '{"model":"models/fgo_sim_ppo_v10_best.onnx"}'
```

600,000스텝 학습은 Ryzen 5 7500F에서 약 11분 걸렸습니다(v7 두 단계와 v8의 실제 기록). `_best.zip`은 최근 100판의 평균 보상이 가장 높았을 때, `_final.zip`은 끝났을 때의 모델입니다.

### GPU 사용

지금 `.venv`의 PyTorch는 CPU 빌드(`2.16.0+cpu`)라서 RTX 5060을 쓰지 못합니다. Transformer나 ResNet처럼 큰 모델을 학습할 때 CUDA 빌드로 바꾸세요.

```powershell
.\.venv\Scripts\python.exe -m pip install "torch==2.16.0+cu132" --index-url https://download.pytorch.org/whl/cu132
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

- **학습, 브리지, 대시보드를 모두 끈 뒤 설치하세요.** Windows에서는 사용 중인 DLL을 바꿀 수 없어 설치가 깨질 수 있습니다. 가상환경을 따로 만들면 더 안전합니다.
- `+cu132`를 빼면 pip가 이미 설치된 것으로 보고 넘어갑니다.
- 이 명령은 `--dry-run`으로 의존성 해결까지만 확인했고, 실제로 설치하지는 않았습니다.
- 기본 MLP(256×256)는 CPU로 충분합니다. 환경 시뮬레이션이 CPU에서 돌기 때문에 GPU로 바꿔도 크게 빨라지지 않을 수 있습니다.

## 2. 환경과 텐서 규격

정의는 모두 [`env/fgo_sim_env.py`](../env/fgo_sim_env.py)에 있습니다. `FGOSimEnv`는 `simulator.BattleEngine`을 감싼 Gymnasium 환경입니다. 한 스텝은 스킬 하나나 카드 한 장이고, **세 번째 카드를 고르면 한 턴이 실행**됩니다.

### 관측: `OBS_DIM = 338`, `float32`, 0~1

| 구간 | 구성 | 차원 |
|---|---|---|
| `0..9` | 전역 | 10 |
| `10..195` | 전열 3명 × 62 | 186 |
| `196..225` | 후열 3명 × 10 | 30 |
| `226..270` | 마스터 스킬 3개 × 15 | 45 |
| `271..297` | 적 3명 × 9 | 27 |
| `298..337` | 손패 5장 × 8 | 40 |

쓰러졌거나 비어 있는 칸은 모두 0입니다.

**전역 (10)**

| 번호 | 내용 |
|---|---|
| 0, 1, 2 | 현재 웨이브, 전체 웨이브, 남은 웨이브 (각각 ÷3) |
| 3 | 턴 ÷ 30 |
| 4 | 스타 ÷ 50 |
| 5 | 이번 턴에 고른 카드 수 ÷ 3 |
| 6, 7, 8 | 첫 번째로 고른 카드의 색 (B, A, Q 원핫) |
| 9 | 오더 체인지 가능 여부 |

**전열 1명 (62 = 기본 12 + 보구 5 + 스킬 3 × 15)**

| 번호 | 내용 |
|---|---|
| 0, 1, 2 | 생존, HP 비율, ATK ÷ 15,000 |
| 3, 4 | NP ÷ 100 (1에서 잘림), 보구 사용 가능 |
| 5 | 현재 타겟에 대한 클래스 상성 ÷ 2 |
| 6, 7, 8 | 공격력·보구 위력 버프 ÷ 1.5, 방어력 버프, 카드 버프 합 ÷ 1.5 |
| 9, 10, 11 | 회피·무적, 도발·거츠, 스턴·스킬 봉인·보구 봉인 |
| 12, 13, 14 | 보구 종류: 전체 공격, 단일 공격, 보조 |
| 15, 16 | 보구 배율 ÷ 12, 보구 색 (B 0, A 0.5, Q 1) |
| 17~61 | 스킬마다 `남은 쿨타임 비율 1 + 효과 벡터 14` |

**효과 벡터 (14)**: 전열 스킬과 마스터 스킬이 같이 씁니다(`_encode_effects`).

| 번호 | 내용 | 번호 | 내용 |
|---|---|---|---|
| 0 | 공격력·보구 위력·특공 | 7 | 도발·거츠 |
| 1 | 방어력·피해 감소 | 8 | 적 방어력·공격력·내성 감소 |
| 2 | 카드 색 버프 | 9 | 스턴·매료·봉인 |
| 3 | 크리티컬·스타 | 10 | 차지 감소 또는 쿨타임 감소 |
| 4 | NP 충전·획득 | 11 | 대상: 아군 전체 |
| 5 | 회복·최대 HP | 12 | 대상: 아군 1명 |
| 6 | 회피·무적 | 13 | 대상: 적 |

10번은 13번이 1이면 차지 감소, 0이면 쿨타임 감소입니다. 지금 필드에서 켜지지 않는 효과는 빠집니다.

**나머지**

| 구간 | 번호별 내용 |
|---|---|
| 후열 (10) | 0 생존, 1 HP 비율, 2 ATK ÷ 15,000, 3 NP ÷ 100, 4 클래스 상성 ÷ 2, 5~7 보구 종류, 8 바로 쓸 수 있는 NP 충전, 9 바로 쓸 수 있는 버프 ÷ 3 |
| 마스터 스킬 (15) | 0 남은 쿨타임 비율, 1~14 효과 벡터 |
| 적 (9) | 0 생존, 1 HP 비율, 2 HP ÷ 250,000, 3 차지 비율, 4 차지 가득 참, 5 현재 타겟, 6 스턴, 7 방어력 감소, 8 전열 첫 번째 서번트의 클래스 상성 ÷ 2 |
| 손패 (8) | 0~2 카드 주인 (전열 원핫), 3~5 색 (B, A, Q), 6 스타 ÷ 10, 7 이미 고름 |

### 행동: `NUM_ACTIONS = 56`

| 번호 | 행동 | 계산식 |
|---|---|---|
| `0..26` | 서번트 스킬 | `서번트×9 + 스킬×3 + 대상 아군` |
| `27..35` | 마스터 스킬 | `27 + 스킬×3 + 대상 아군` |
| `36..44` | 오더 체인지 | `36 + 전열×3 + 후열` |
| `45..47` | 적 타겟 지정 | `45 + 적` |
| `48..52` | 커맨드 카드 | `48 + 손패` |
| `53..55` | 보구 | `53 + 전열` |

`env.action_masks()`가 가능한 행동을 `bool[56]`로 돌려줍니다. 마스크가 막은 행동을 `step()`에 넣으면 `ValueError`가 납니다.

- 대상이 필요 없는 스킬은 대상 0번만 열립니다.
- 카드를 한 장이라도 고르면 그 턴에는 카드와 보구만 고를 수 있습니다.
- 타겟 지정은 턴마다 한 번입니다.
- 오더 체인지가 금지된 스토리 퀘스트에서는 `36..44`가 모두 닫힙니다.

### 보상

보상은 세 번째 카드로 턴이 실행될 때 계산합니다.

| 상황 | 기본 | `--speed-clear` |
|---|---|---|
| 대미지 | `0.6 × min(대미지 ÷ 웨이브 HP, 1.5)` | 같음 |
| 웨이브 클리어 | `3.0 + 남아 있던 적 1명당 1.0` | 같음 |
| └ 그 웨이브를 1턴에 클리어 | - | `+2.5` |
| └ 카드 1장 / 2장 만에 클리어 | - | `+0.30` / `+0.15` |
| 클리어 못 한 턴의 처치 / 브레이크 | 1명당 `+1.0` / 게이지당 `+0.8` | 같음 |
| 아군 사망 | 1명당 `-1.5` | 같음 |
| 전투가 이어지는 턴 | `-0.3` | `-0.65` |
| 승리 | `18 + 0.25 × (30 - 턴)` | `18 + 0.45 × (30 - 턴)` |
| └ 최소 턴 / 최소 턴 + 1 | - | `+14` / `+7` |
| 패배 / 30턴 초과 | `-12` / `-10` | 같음 |
| 가득 찬 NP에 단일 대상 충전 | - | `-0.2` (바로 적용) |
| 쿨타임이 없는 대상에게 쿨타임 감소 | - | `-0.2` (바로 적용) |

- **최소 턴**은 `웨이브 수 + 모든 브레이크 게이지 수`입니다. 대미지가 다음 게이지로 넘어가지 않기 때문입니다. 게이지 2개짜리 단일 웨이브 보스는 3턴이 만점입니다.
- **스스로 퇴장한 서번트는 사망으로 세지 않습니다.** 아라쉬의 보구, 진궁의 아군 희생, 하베트로트의 스킬처럼 아군 효과(`FORCE_DEATH`, `INSTANT_DEATH`, `HP_LOSS_LETHAL`)로 쓰러진 경우입니다.
- `laplace/eval.py`와 `laplace/quest_eval.py`는 `--speed-clear` 없이 기본 보상으로 평가합니다. **학습 로그의 보상과 평가 보상을 비교하지 마세요.**

### 관측에 없는 정보

v10 설계에서 가장 먼저 볼 부분입니다. 지금 정책은 아래를 구분하지 못합니다.

| 빠진 정보 | 결과 |
|---|---|
| 브레이크 게이지 수 | 마지막 게이지인지 알 수 없음. `--include-break-obs`로 넣을 수 있음 |
| 적 클래스, 적 스킬, 보스 기믹 | 전열과의 상성 값으로만 짐작. 가웨인의 햇빛, 케르눈노스의 저주를 볼 수 없음 |
| 100%를 넘는 NP | 200%, 300% 오버차지를 구분하지 못함 |
| 필드 특성, 버프 남은 턴, 크리티컬 버프 | 버프를 기다리거나 아낄 근거가 없음 |
| 서번트가 누구인지 | 효과 벡터 14개로 줄이면서 특공 조건, 발동형 효과 등이 사라짐 |

`--include-break-obs`는 적마다 1차원을 더해 관측을 341차원으로 만듭니다. 손패 구간도 `301..340`으로 밀립니다. **341차원 모델은 지금 배포할 수 없습니다.** 브리지, `server/advisor.py`, `laplace/bc_pretrain.py`, `laplace/export_onnx.py`의 검증이 모두 338차원을 씁니다.

## 3. 학습 과정

v7은 BC → 주회 → 일반화 순서로 만들었습니다(커밋 `08cf4ba`). 체크포인트에서 확인한 값은 다음과 같습니다.

| 단계 | 결과물 | 학습량 | 시작 학습률 |
|---|---|---|---|
| 0. BC | `fgo_sim_bc_v7` | 승리 938판, 행동 14,428개 | - |
| 1. 주회 | `fgo_sim_ppo_v7_stage1` | 600,000스텝 | 1.5e-4 |
| 2. 일반화 | `fgo_sim_ppo_v7` | 600,000스텝 | 1e-4 |
| 추가 학습 | `fgo_sim_ppo_v8` | 600,000스텝 | 8e-5 |
| 추가 학습 | `fgo_sim_ppo_v9` | 600,000스텝 | 7e-5 |

학습률은 모두 5e-5까지 선형으로 줄어듭니다. 단계별 `--*-prob` 값은 체크포인트에 남지 않습니다. 아래 0, 1단계 명령은 `laplace/bc_pretrain.py`의 예시 설정에 위 학습률을 넣은 것이고, 2단계 명령은 v8에서 v9를 학습할 때 실제로 쓴 설정입니다.

### 0단계: Lookahead 행동 복제

Lookahead 플래너가 주회 전투를 하고, 빠르게 이긴 판만 모아 새 정책을 가르칩니다. 가치망도 할인 보상으로 함께 학습하므로 PPO가 무작위 critic으로 시작하지 않습니다.

```powershell
.\.venv\Scripts\python.exe -m laplace.bc_pretrain --episodes 1500 --model models/archive/fgo_sim_ppo_v8_best.onnx --save-dataset data/bc_demos_v10.npz --save models/fgo_sim_bc_v10
# 저장한 데이터로 다시 학습
.\.venv\Scripts\python.exe -m laplace.bc_pretrain --load-dataset data/bc_demos_v10.npz --epochs 50 --save models/fgo_sim_bc_v10
```

- 기본으로 `웨이브 수 + 1`턴 안에 이긴 판만 씁니다(`--max-extra-turns`).
- 가치망은 이긴 판만 봤기 때문에 처음에는 낙관적입니다.

### 1단계: 4축 주회 (`--resume`)

```powershell
.\.venv\Scripts\python.exe -m laplace.train --resume models/fgo_sim_bc_v10.zip --pool atlas_na_train --timesteps 600000 --meta-prob 1.0 --farming-prob 1.0 --append-prob 0.8 --ce-prob 0.9 --field-prob 0.3 --speed-clear --lr 1.5e-4 --device cpu --save-prefix fgo_sim_ppo_v10_stage1 --log-dir logs_v10_stage1
```

`--meta-prob`는 아래 세 파티 중 하나를 같은 확률로 뽑습니다. 4번째 축은 스스로 퇴장하는 서번트입니다.

| 축 | 파티 |
|---|---|
| `1dps_system` | 전체 보구 딜러 1명 + 버스터, 아츠, 퀵 시스템 서포터 |
| `2dps_multicore` | NP를 스스로 채우는 딜러 2명 + 범용 서포터. 주회 퀘스트의 절반은 `1/2/1`처럼 적 수가 고르지 않음 |
| `3dps_relay` | 딜러 3명이 한 웨이브씩 처리. 시작 NP 예장을 주로 장착 |
| 자진 퇴장 | 릴레이의 40%는 아라쉬, 하베트로트, 오다 노부카츠, 진궁 중 1명을 전열에 확정 배치 |

### 2단계: 일반화와 스토리 보스

```powershell
.\.venv\Scripts\python.exe -m laplace.train --resume models/fgo_sim_ppo_v10_stage1_best.zip --pool atlas_na_train --timesteps 600000 --story-boss-prob 0.15 --meta-prob 0.35 --farming-prob 0.45 --break-bar-prob 0.4 --append-prob 0.7 --ce-prob 0.9 --field-prob 0.3 --speed-clear --lr 7e-5 --device cpu --save-prefix fgo_sim_ppo_v10 --log-dir logs_v10
```

| 인자 | 확률로 바뀌는 것 |
|---|---|
| `--story-boss-prob` | 스토리 보스 12종 중 하나. 실제 필드와 오더 체인지 금지까지 적용 |
| `--break-bar-prob` | 일반 퀘스트의 마지막 보스에 브레이크 게이지 1개 |
| `--field-prob` | 필드 특성 1~2개 (햇빛, 물가, 도시, 숲, 불타는 필드) |
| `--farming-prob` | 3턴 클리어가 가능한 낮은 HP의 퀘스트 |
| `--ce-prob` | 서번트마다 개념예장 장착 (21종 중 15종 사용) |
| `--append-prob` | 서번트마다 어펜드 2 (Lv.10)와 어펜드 5 (Lv.1~10)를 따로 해금 |

### PPO 설정과 진단

`train.new_model`의 값입니다: `n_steps=512`, `batch_size=256`, `n_epochs=10`, `gamma=0.99`, `gae_lambda=0.95`, `clip_range=0.2`, `ent_coef=0.015`, 정책과 가치망 각각 `[256, 256]` Tanh. 전체 파라미터는 319,801개이고, ONNX로 나가는 정책 쪽은 166,968개입니다.

`<log-dir>/training_history.csv`에 승률, 턴, 보상, ELO형 점수, 정책·가치 손실, 엔트로피, KL, explained variance가 쌓입니다. ELO형 점수는 보상, 턴, 승률로 만든 지표이며 실제 대전 결과가 아닙니다. **대시보드 차트는 `logs/`만 읽습니다.** 실시간으로 보고 싶고 다른 학습이 `logs/`를 쓰지 않는다면 `--log-dir`을 빼세요.

## 4. 표준 벤치마크

새 모델은 아래 세 가지를 같은 조건으로 돌려 v8과 비교하세요. 지금 배포된 모델은 v9지만 v8과 성능이 같은 수준이라 기준은 v8로 둡니다.

### 미학습 서번트 63명

```powershell
.\.venv\Scripts\python.exe -m laplace.eval --env sim --pool atlas_na_unseen --episodes 50 --seed 100 --model models/archive/fgo_sim_ppo_v8_best.zip
```

`--seed`는 `--seed-start`의 줄임으로 인식됩니다. 재측정 값은 2026-12-25에 현재 시뮬레이터(Pass 8)에서 위 명령으로 잰 것입니다.

| 모델 | 승률 | 평균 턴 | 평균 보상 | 처음 기록한 값 (승률 / 턴 / 보상) |
|---|---|---|---|---|
| 랜덤 | 62.0% | 11.81 | 9.36 | - |
| v5 | 98.0% | 9.55 | 29.19 | 100% / 10.52 / 30.59 |
| v6 | 98.0% | 9.57 | 29.21 | 기록 없음 |
| v7 | 100.0% | 9.00 | 30.69 | 98% / 8.80 / 30.03 |
| **v8 (기준)** | **100.0%** | **8.76** | **30.88** | **100% / 8.90 / 30.85** |
| v9 (배포 중) | 100.0% | 8.88 | 31.20 | 100% / 8.88 / 31.20 |

- 처음 기록한 값은 커밋 메시지에 있는 값입니다. 그 뒤에 시뮬레이터가 바뀌었으므로 **새 모델은 재측정 열과 비교하세요.** 시뮬레이터가 또 바뀌면 v8도 다시 재야 합니다.
- **50판은 비슷한 모델을 가르기에 부족합니다.** 1판이 2%p입니다. 후보를 고를 때는 `--episodes 300` 이상으로 다시 재세요.
- 이 평가에는 예장, 브레이크 게이지, 스토리 보스가 나오지 않습니다.

같은 명령을 `--episodes 300`으로 늘린 결과입니다.

| 모델 | 승률 | 평균 턴 | 평균 보상 |
|---|---|---|---|
| 랜덤 | 72.0% | 13.02 | 13.72 |
| v7 | 99.3% | 8.90 | 30.69 |
| **v8** | **99.3%** | **8.69** | **31.10** |
| v9 | 99.0% | 8.77 | 30.85 |

50판에서는 v9의 보상이 높고 300판에서는 v8이 높습니다. 시드 10000~10999의 1,000판을 짝지어 비교하면 v8은 99.2% / 8.64턴 / 31.23, v9는 99.6% / 8.70턴 / 31.37입니다. 보상 차이는 +0.14 ± 0.32(95% 신뢰구간)이므로 **두 모델은 구분되지 않습니다.** 새 모델이 더 좋다고 말하려면 이 정도 비교에서 차이가 오차를 넘어야 합니다.

### 스토리 보스 12종

```powershell
.\.venv\Scripts\python.exe -m laplace.quest_eval --quest all_story --episodes 30 --model models/archive/fgo_sim_ppo_v8_best.zip
```

기본 파티(쿠 훌린, 제갈공명, 알트리아 캐스터, 알트리아, 헤라클레스, 마슈, 보구 1레벨)로 v8이 낸 결과입니다. 랜덤은 모두 0%입니다.

| 보스 | v8 승률 | 보스 | v8 승률 |
|---|---|---|---|
| `camelot_gawain` | 10.0% | `lb4_arjuna_alter` | 0.0% |
| `camelot_lion_king` | 6.7% | `lb5_demeter` | 0.0% |
| `babylonia_tiamat` | 3.3% | `lb5_aphrodite` | 3.3% |
| `lb1_ivan` | 0.0% | `lb6_barghest` | 0.0% |
| `lb2_skadi_valkyrie` | 0.0% | `lb6_cernunnos` | 0.0% |
| `lb3_qsh` | 0.0% | `lb6_oberon_vortigern` | 0.0% |
| | | **평균** | **1.9%** |

v9는 평균 1.4%입니다(사자왕 13.3%, 가웨인 3.3%, 나머지 0%). 스토리 보스를 15% 섞어 60만 스텝을 더 학습해도 오르지 않았으므로, 같은 구조로 학습량만 늘리는 방법은 추천하지 않습니다.

정책만 쓴 결과이며 Lookahead는 켜지 않았습니다. 예장 없는 고정 파티라서 파티 자체의 한계도 섞여 있습니다. 덱까지 맞춘 승률은 `trismegistus/orchestrator.py`나 `sheba/deck_builder.py`로 확인하세요.

### Lookahead 회귀 테스트

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_lookahead.py
```

아르퀘이드 + 더블 코얀스카야의 3턴 클리어, 최저 난수(0.90배)에서도 웨이브를 확실히 끝내는지, 스타 스킬의 가치 등을 검사합니다. 테스트는 49개입니다.

**이 테스트는 `models/archive/fgo_sim_ppo_v5_best.onnx`를 직접 지정해 돌아갑니다.** 새 모델로 검사하려면 이렇게 실행하세요.

```powershell
.\.venv\Scripts\python.exe -c "import sys, pytest; sys.path.insert(0, 'tests'); import test_lookahead as t; t.MODEL = 'models/archive/fgo_sim_ppo_v8_best.onnx'; raise SystemExit(pytest.main(['-q', '--import-mode=prepend', 'tests/test_lookahead.py']))"
```

모델을 바꾸면 실패가 나오지만 대부분 플래너 문제가 아닙니다. 일부 테스트가 "정책 혼자서는 스킬을 낭비하고 3턴 클리어도 못 한다"는 v5의 약점을 전제로 하기 때문입니다.

| 모델 | 통과 | 전제가 맞지 않아 실패 | 실제로 확인할 실패 |
|---|---|---|---|
| v5 (테스트에 지정) | 49 | 0 | 0 |
| v8 | 46 | 3 | 0 |
| v9 (배포 중) | 40 | 8 | 1 |

- v9는 Lookahead 없이도 아르퀘이드 3턴 클리어에 성공해서 `test_policy_alone_misses_the_three_turn_clear`가 실패합니다. 좋아진 결과입니다.
- **확인이 필요한 1건**은 `test_easy_wave_keeps_order_change_and_skills[later_waves1-2]`입니다. v9와 함께 쓰면 플래너가 쉬운 웨이브에서 필요 없는 스킬을 1개 씁니다.
- 플래너의 3턴 클리어와 0.90배 테스트는 v5, v8, v9에서 모두 통과합니다.

## 5. 배포 규격

브리지는 아래 규격만 맞으면 어떤 구조의 모델이든 받습니다. SB3로 만들지 않아도 됩니다.

| | 이름 | 형태 | 자료형 |
|---|---|---|---|
| 입력 | `obs` | `[batch, 338]` | `float32` |
| 입력 | `action_mask` | `[batch, 56]`, 1이 가능 | `float32` |
| 출력 | `masked_logits` | `[batch, 56]`, 불가능한 행동은 `-1e9` | `float32` |

이름까지 같아야 합니다. `advisor.PolicyRunner`가 `masked_logits`에 softmax를 적용해 확률을 만듭니다. 출력을 이름으로 요청하므로 `value` 같은 출력을 추가해도 기존 코드에는 영향이 없습니다.

v8은 653.8 KB이고, 변환했을 때 PyTorch와 100/100 같은 행동을 골랐습니다. 지연 시간은 CPU 평균 0.024 ms로 기록되어 있으며, 다른 학습이 돌아가는 상태에서 다시 재면 0.031 ms였습니다.

`laplace/export_onnx.py`는 SB3의 `features_extractor → mlp_extractor.policy_net → action_net`만 변환합니다. 이 구조를 벗어난 모델은 위 규격에 맞춰 직접 `torch.onnx.export`를 호출하세요.

### 모델 교체

- **API**: `POST /v1/reload`에 `{"model": "models/....onnx"}`. 경로는 브리지를 실행한 폴더 기준입니다. 파일이 없으면 404를 돌려주고, 실패하면 기존 모델을 계속 씁니다. `--api-key`를 켰다면 `X-API-Key` 헤더가 필요합니다.
- **대시보드**: `http://127.0.0.1:8768`에서 모델을 고르고 교체합니다. `models/*.onnx`만 나옵니다.
- **확인**: `Invoke-RestMethod http://127.0.0.1:8765/v1/health`의 `model` 값을 보세요. `obs_dim`은 모델의 입력 크기일 뿐이라 모델 검사에는 쓸 수 없습니다.

> `/v1/reload`는 입력 크기를 검사하지 않습니다. 규격이 다른 모델도 교체는 성공하고 다음 `/v1/decide`에서 실패합니다. 먼저 `laplace/export_onnx.py`의 검증을 통과시키세요.

### 기본 모델

| 스크립트 | `--model`이 없을 때 |
|---|---|
| `server/bridge_server.py`, `server/advisor.py`, `server/web_advisor.py`, `laplace/bc_pretrain.py`, `sheba/deck_builder.py`, `sheba/scout_redeck.py`, `trismegistus/orchestrator.py` | v9 `.onnx` (`server.advisor.DEFAULT_MODEL`) |
| `launch_fgagent.bat`로 켠 브리지 | v9 `.onnx` (`--model`로 지정) |
| `sheba/deck_net.py` (`--policy`) | `models/`에서 번호가 가장 큰 `fgo_sim_ppo_v*_best.onnx` |
| `laplace/quest_eval.py`, `laplace/export_onnx.py` | v9 `.zip` |
| `laplace/eval.py` | 방금 학습한 `fgo_sim_ppo_best.zip`이 있으면 그것, 없으면 v9 `.zip` |

이전 모델은 `models/archive/`에 있습니다.

## 6. v10 이후 구조 제안

추천 순서는 **A → B → C**입니다. A는 338차원 규격을 그대로 써서 바로 배포할 수 있고, 관측이 부족한지 모델이 부족한지도 구분해 줍니다.

### A. 토큰 Self-Attention (규격 변경 없음)

지금 MLP는 338개 숫자를 순서대로만 봅니다. 서번트, 스킬, 적, 카드를 토큰 18개로 나누면 "이 카드는 이 서번트의 것" 같은 관계를 배우기 쉽습니다. 저장소 루트에 파일 두 개를 만드세요. 아래 코드는 이어 학습, ONNX 변환, Lookahead 실행까지 확인했습니다.

`laplace/token_policy.py`

```python
import torch
import torch.nn as nn
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor

# (토큰 수, 토큰 차원): env/fgo_sim_env.py `_get_obs`가 쓰는 순서 그대로
GROUPS = [(1, 10), (3, 62), (3, 10), (3, 15), (3, 9), (5, 8)]  # global, front, reserve, master, enemy, hand
N_TOKENS = sum(n for n, _ in GROUPS)  # 18


class TokenExtractor(BaseFeaturesExtractor):
    def __init__(self, observation_space, d_model=64, n_heads=4, n_layers=2):
        super().__init__(observation_space, features_dim=N_TOKENS * d_model)
        assert observation_space.shape[0] == sum(n * d for n, d in GROUPS)  # 338
        self.proj = nn.ModuleList(nn.Linear(d, d_model) for _, d in GROUPS)
        self.pos = nn.Parameter(torch.randn(1, N_TOKENS, d_model) * 0.02)  # 종류 + 슬롯 임베딩
        layer = nn.TransformerEncoderLayer(d_model, n_heads, 4 * d_model, dropout=0.0, batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(layer, n_layers, enable_nested_tensor=False)

    def forward(self, obs):
        tokens, start = [], 0
        for (n, d), proj in zip(GROUPS, self.proj):
            tokens.append(proj(obs[:, start:start + n * d].reshape(-1, n, d)))
            start += n * d
        return self.encoder(torch.cat(tokens, dim=1) + self.pos).flatten(1)
```

`make_token_init.py`

```python
from sb3_contrib import MaskablePPO
from env.fgo_sim_env import FGOSimEnv
from token_policy import TokenExtractor

model = MaskablePPO(
    "MlpPolicy", FGOSimEnv(pool_mode="atlas_na_train"),
    n_steps=512, batch_size=256, n_epochs=10, gamma=0.99, gae_lambda=0.95, seed=42, device="cpu",
    policy_kwargs=dict(
        features_extractor_class=TokenExtractor,
        features_extractor_kwargs=dict(d_model=64, n_heads=4, n_layers=2),
        net_arch=dict(pi=[256], vf=[256]),
    ),
)
model.save("models/fgo_sim_token_init")
print(f"{sum(p.numel() for p in model.policy.parameters()):,} parameters")
```

체크포인트에 구조가 함께 저장되므로 그다음부터는 기존 스크립트를 그대로 씁니다.

```powershell
.\.venv\Scripts\python.exe make_token_init.py
.\.venv\Scripts\python.exe -m laplace.train --resume models/fgo_sim_token_init.zip --pool atlas_na_train --timesteps 1000000 --meta-prob 0.35 --farming-prob 0.45 --story-boss-prob 0.15 --break-bar-prob 0.4 --append-prob 0.7 --ce-prob 0.9 --field-prob 0.3 --speed-clear --device auto --save-prefix fgo_sim_token --log-dir logs_token
.\.venv\Scripts\python.exe -m laplace.export_onnx --model models/fgo_sim_token_best.zip --out models/fgo_sim_token_best.onnx
```

| | MLP (v8) | 위 Transformer |
|---|---|---|
| 전체 파라미터 | 319,801 | 713,785 |
| ONNX 크기 | 653.8 KB | 1,710.7 KB |
| CPU 추론 (같은 PC, 학습 중에 측정) | 0.031 ms | 0.267 ms |

- 추론은 1 ms보다 짧지만, Lookahead는 한 턴에 정책을 여러 번 부릅니다. **모델 크기를 키우면 Lookahead 시간도 재세요.** 12후보로 한 번 쟀을 때 208 ms였습니다.
- **`laplace/bc_pretrain.py`는 이 구조를 지원하지 않습니다.** 항상 기본 MLP를 새로 만들고, 옵티마이저에도 `features_extractor`의 가중치를 넣지 않습니다. 둘 다 고쳐야 BC를 쓸 수 있습니다.
- 성능은 아직 학습해 보지 않아 알 수 없습니다.

### B. 기믹 플래그와 캐릭터 임베딩 (관측 변경)

스토리 보스에는 A보다 이쪽이 효과가 클 것으로 예상합니다. [관측에 없는 정보](#관측에-없는-정보)를 채우는 작업입니다.

1. **기믹 플래그**: 브레이크 게이지 수, 적 클래스, 100%를 넘는 NP, 필드 특성, 보스 전용 상태. 처음 보는 서번트에도 통하므로 먼저 해 보세요.
2. **캐릭터 임베딩**: 효과 벡터에 작은 ID 임베딩을 더합니다. 효과 벡터로 표현하지 못하는 특성을 보완할 수 있지만, **미학습 서번트 63명의 ID는 학습되지 않습니다.** 학습 중에 ID를 일정 확률로 "모름"으로 바꾸고, 평가할 때도 "모름"을 넣으세요. 그러지 않으면 일반화 성능이 떨어집니다.

관측을 바꾸면 함께 고쳐야 하는 곳입니다. 하네스는 고칠 필요가 없지만, 앱에 들어 있는 모델 쪽 코드(`scripts/ai/laplace/`의 `ObsBuilder338.kt`, `ObsBuilder1611.kt`)는 똑같이 바꾸고 `android/`에서 `./gradlew :scripts:test`의 `ObsParityTest`로 확인합니다.

| 파일 | 고칠 것 |
|---|---|
| `env/fgo_sim_env.py` | `OBS_DIM`, `_get_obs`. 기존 338개 뒤에 붙이면 이전 모델은 앞부분만 잘라 쓸 수 있음 |
| `server/advisor.py` | `build_env_from_state_dict`가 새 정보를 채우도록. `PolicyRunner`가 모델의 입력 크기에 맞추도록 |
| `laplace/bc_pretrain.py` | 새 `OBS_DIM`으로 데이터셋을 다시 만들기 |
| `laplace/export_onnx.py` | 새 관측 크기로 검증 |

`laplace/lookahead.py`는 환경의 `_get_obs`를 그대로 실행하므로 대개 고칠 것이 없습니다. 다만 `np.clip`과 `_encode_effects`를 빠른 버전으로 바꿔 쓰니, `test_fast_observation_is_the_env_observation`으로 확인하세요.

### C. MCTS와 Lookahead 개선

지금 [`laplace/lookahead.py`](../laplace/lookahead.py)는 트리 탐색이 아닙니다. 턴 전체 계획을 후보로 만들고, 전투를 복사해 1~3턴 돌린 뒤, 사람이 정한 가중치로 점수를 매깁니다. 후보는 정책 샘플, 스킬을 아끼는 턴, 웨이브마다 보구 한 번씩 쓰는 계획 등입니다.

AlphaZero 방식으로 바꿀 때 참고할 점입니다.

- **재사용할 부분**: `_PlanEnv.fork`가 빠른 상태 복사를 제공합니다. 시뮬레이션마다 난수를 따로 쓰고 남은 덱도 다시 섞으므로 숨은 정보를 보지 않습니다.
- **확률 노드**: 대미지, 크리티컬, 카드 배분, 효과 성공이 모두 확률적입니다. 결정론적 MCTS를 그대로 쓰면 운 좋은 결과를 고릅니다. 턴 단위 매크로 행동에 확률 노드를 두거나 Gumbel, Stochastic MuZero 계열을 검토하세요.
- **가치망**: `_Planner._position`의 고정 가중치를 학습한 가치로 바꾸는 것이 가장 작은 첫 실험입니다. 지금 ONNX에는 가치 출력이 없으므로 `value` 출력을 추가하거나 `.zip`의 `policy.predict_values`를 쓰세요.
- **정책 반복**: `laplace/bc_pretrain.py`는 플래너가 고른 행동 하나만 정답으로 씁니다. 방문 횟수나 후보 점수의 분포를 목표로 바꾸고, 새 정책으로 데이터를 다시 모으면 전문가 반복이 됩니다. 이긴 판만 남기는 필터도 바꿔야 보스전을 배울 수 있습니다.
- **지킬 것**: 실제 전투의 난수는 0.90까지 낮아집니다. 웨이브를 끝내는 판단은 `DAMAGE_ROLL_FLOOR`(0.90) 기준을 유지하세요.

브리지는 기본으로 후보 12개, 2턴을 봅니다. `--lookahead`로 켜고 `--lookahead-candidates`, `--lookahead-horizon`(1~3)으로 조절합니다. `--to-the-end`를 더하면 [`laplace/rollout_search.py`](../laplace/rollout_search.py)로 전투가 끝날 때까지 둡니다.

### D. DeckNet: 덱 시너지 모델

[`sheba/deck_net.py`](../sheba/deck_net.py)는 덱과 퀘스트를 특징 445개로 바꿔 승률과 덱 점수를 예측하는 MLP입니다(파라미터 360,194개). 수백 개 덱을 먼저 거른 뒤 상위 몇 개만 시뮬레이션합니다.

```powershell
.\.venv\Scripts\python.exe -m sheba.deck_net train --samples 150 --epochs 25 --save models/deck_net.pt
.\.venv\Scripts\python.exe -m sheba.deck_net recommend --quest camelot_gawain --model models/deck_net.pt --pool-size 18
```

- 전투 모델이 이기는 덱을 배우므로, **전투 모델이 크게 바뀌면 다시 학습해야 합니다.**
- 지금 모델(`sheba_mlp_v5`)을 만든 명령은 [GAME_UPDATE.md](GAME_UPDATE.md) 2단계에 있습니다. 바꾸기 전에 `compare`로 지금 모델과 비교하세요.
- A의 서번트 토큰을 덱 6명에 적용해 Set Transformer로 바꾸는 것이 자연스러운 다음 단계입니다.

## 7. 배포 전 확인

- [ ] 미학습 서번트 벤치마크를 v8과 같은 시드, 같은 시뮬레이터로 비교
- [ ] `laplace/quest_eval.py --quest all_story` 결과가 v8보다 나빠지지 않음
- [ ] 새 모델로 `tests/test_lookahead.py` 실행. 실패가 있으면 전제 조건 때문인지 플래너 때문인지 확인
- [ ] `laplace/export_onnx.py`의 Action Match가 100%
- [ ] 이전 모델 이름을 적어 두고 교체 (되돌릴 때 `/v1/reload`에 사용)
- [ ] `.zip`도 함께 커밋. ONNX만 있으면 다음 사람이 이어서 학습할 수 없음

## 참고

- 시뮬레이터 사용법: [`simulator/README.md`](../simulator/README.md)
- 아직 구현되지 않은 게임 규칙: [`simulator/docs/KNOWN_GAPS.md`](../simulator/docs/KNOWN_GAPS.md)
- 브리지 요청과 응답 형식: [`FGA_BRIDGE_API.md`](FGA_BRIDGE_API.md)
- 전체 현황: [`HANDOFF.md`](../HANDOFF.md)
