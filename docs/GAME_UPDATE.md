# 게임이 업데이트되면 할 일

새 서번트, 새 특이점, 새 개념예장이 한국 서버에 나왔을 때의 순서입니다. 명령은 저장소 맨 위 폴더에서 실행합니다.

**사람이 버튼으로 하는 방법은 [`DATA_PAGE.md`](DATA_PAGE.md)에 있습니다.** 아래는 그 버튼이 하는 일과 모델까지 바꿀 때의 순서입니다.

## 언제 해야 하나

| 나온 것 | 데이터 (1단계) | 모델 재학습 (2단계) |
|---|---|---|
| 매주 바뀌는 주간 미션 | **안 해도 됨.** 앱이 미션 화면의 글을 직접 읽음 | 안 해도 됨 |
| 처음 보는 특성이나 문장의 미션 | 해야 함 | 안 해도 됨 |
| 새 특이점, 새 프리 퀘스트 | 해야 함 | 안 해도 됨 |
| 새 서번트 | 해야 함 | 권장. 아래 "재학습이 꼭 필요한 때" 참고 |
| 스킬·보구 강화 (강화 퀘스트) | 해야 함 | 많이 바뀌었을 때만 |
| 새로운 종류의 스킬 효과나 전투 규칙 | 시뮬레이터를 먼저 고쳐야 함 | 꼭 필요 |

**한국 서버가 기준입니다.** 일본 서버는 전투, 스토리, 계정 읽기, 파티 넣기, 키우기, 요일 퀘스트, 돌 캐기까지 되고(2027-01-01), 빠진 것은 [`REQUIREMENTS.md`](REQUIREMENTS.md)의 R29에 있습니다.

원본은 Atlas Academy이고, `https://api.atlasacademy.io/info`가 서버별 자료 버전을 알려 줍니다. 앱이 쓰는 서번트와 예장은 **일본 자료 전부**이고, 한국에 이미 있는 것은 KR 자료입니다(`harness/atlas_cards.py`). 스킬과 보구는 강화 단계별로 다 들어 있고, 계정에서 읽은 강화 상태가 어느 것을 쓸지 정합니다. 이름과 그림은 KR 자료, 시뮬레이터의 서번트와 스토리의 적은 아직 NA 자료입니다.

## 1단계: 데이터

```powershell
.\.venv\Scripts\python.exe -m harness.game_data status   # 원본이 바뀌었는지
.\.venv\Scripts\python.exe -m harness.game_data update   # 받아서 앱의 파일까지 모두 다시 만들기 (10분쯤, 처음에는 더 걸림)
```

`update`가 하는 일은 순서대로 22가지입니다. 앞의 결과를 뒤에서 쓰므로 하나씩 따로 돌리지 않는 것이 좋습니다. 중간에 멈추면 몇 번째였는지 알려 주고, 고친 뒤 `update --from <번호>`로 이어 갑니다.

| 번호 | 만드는 것 |
|---|---|
| 1~4 | 서번트의 능력치·스킬·보구, 여러 모습의 보구, 발동형 스킬, 재료와 강화 전 스킬 (`data/`, `simulator/data/`) |
| 5 | 이름과 초상화 |
| 6 | 전투 화면에 나오는 짧은 이름과 그 글자 |
| 7 | 주간 미션의 단어, 프리 퀘스트와 요일 퀘스트의 적과 재료 드롭률, 챕터 배너 |
| 8~9 | 스토리 전투. 새 챕터는 스스로 찾아 받음 |
| 10 | 스토리 밖의 전투: 프리 퀘스트, 요일 퀘스트, 막간의 이야기, 강화 퀘스트. 시바가 파티를 고를 때 씀 |
| 11~17 | 퀘스트 이름의 글자, 얼굴, 그림, 목록, 파티에 쓰는 서번트와 예장(`atlas_cards`), 파티 (앱이 쓰는 형태) |
| 18 | 일본 서버의 자료 |
| 19 | 전투 표 |
| 20~22 | 앱과 PC가 같은 답을 내는지 비교하는 시험 자료 |

한국의 새 커맨드 코드(각인)는 여기에 없습니다. `chaldeas/data`를 새로 받은 뒤 `-m harness.port_codes`를 따로 돌리면 묶음에 들어갑니다. 새 버프 아이콘도 여기에 없습니다. `-m harness.port_buffs`를 따로 돌립니다. 이 그림은 이름이 코드와 짝이라 묶음에 넣지 않고 앱과 함께 배포합니다.

**일본 서버의 자료**(`harness/japan.py`)는 한국에 없는 서번트와 예장, 재료, 커맨드 코드를 한국 자료에 더하고(`servers/Jp`, `Jp/items`, `Jp/command_codes`), 화면과 비교하는 이름과 글자, 챕터 배너, 주간 미션의 문장은 일본 것을 따로 둡니다. 한국 파일은 건드리지 않습니다. 이것만 다시 만들려면 아래처럼 돌립니다. `--fresh`를 빼면 `harness_cache`에 있는 목록을 그대로 씁니다.

```powershell
.\.venv\Scripts\python.exe -m harness.japan android/app/src/main/assets --fresh
```

글자를 그리는 글꼴(Noto Sans CJK)은 안드로이드의 `/system/fonts/NotoSansCJK-Regular.ttc`를 `harness_cache/fonts`에 복사해 둡니다.

일본 자료도 묶음에 들어갑니다(형식 4, 0.1.3부터). 0.1.2까지의 앱은 이 묶음을 받지 못하고, `새 버전의 앱이 필요합니다`가 뜹니다.

Windows의 Noto Sans KR 글꼴이 있어야 합니다. 모델은 건드리지 않습니다.

확인할 것:

- `git diff --stat`에서 서번트와 전투의 수가 늘기만 했는지 봅니다. 줄었으면 원본이 바뀐 것입니다.
- `... is left out: unsupported enemy class ...`가 나온 전투는 시뮬레이터가 모르는 적이 있어 뺀 것입니다. 앱은 그 전투를 처음 보는 전투처럼 싸우고, 학습용 목록(`story_db.list_battles`)에도 나오지 않습니다.
- `7번`이 모르는 미션 문장이나 단어를 알려 주면 `harness/missions.py`의 `SENTENCES`나 `TRAITS`에 더합니다.
- `parse_servant(데이터, skipped=목록)`으로 새 서번트의 스킬 중 시뮬레이터가 모르는 효과가 있는지 봅니다. 있으면 [KNOWN_GAPS.md](../simulator/docs/KNOWN_GAPS.md)에 적고, 전투를 좌우하는 효과면 학습 전에 시뮬레이터에 넣습니다.
- 앱과 PC를 비교하는 자료(`android/scripts/src/test/resources`의 `ai`와 `decks`)도 함께 바뀝니다. 아래 3단계의 시험을 꼭 돌립니다.

## 2단계: 모델 재학습

### 재학습이 꼭 필요한 때

세 모델은 서번트의 번호가 아니라 능력치, 스킬 효과, 특성을 숫자로 바꾼 값을 받습니다. 그래서 **새 서번트도 데이터만 넣으면 바로 쓸 수는 있고**, 학습에서 못 본 조합이라 판단이 서툴 수 있습니다. 아래 벤치마크로 확인하고 정합니다.

- 새 서번트를 넣은 파티의 승률이 비슷한 다른 파티보다 뚜렷이 낮으면 재학습합니다.
- 시뮬레이터의 규칙이나 관측 값의 크기가 바뀌었으면 반드시 재학습합니다.

### 새 서번트를 실제로 배우게 하기

`atlas_na_train`은 목록의 **앞 360명**만 씁니다(`env/fgo_sim_env.py`의 `ATLAS_NA_TRAIN_SPLIT`). 새 서번트는 목록 끝에 붙어 평가용인 `atlas_na_unseen`에 들어가므로, 그대로 학습하면 **새 서번트를 배우지 못합니다.** 학습할 때 `--pool atlas_na_all`을 주거나 `ATLAS_NA_TRAIN_SPLIT`을 늘리세요. 이때는 `atlas_na_unseen` 점수가 더 이상 "처음 보는 서번트" 점수가 아니므로 스토리 보스 결과로 비교합니다.

### 순서

뒤의 모델이 앞의 모델로 싸운 결과를 배우므로 이 순서를 지킵니다.

1. **라플라스 (전투)**: 규격과 설정은 [MODEL_DEV_GUIDE.md](MODEL_DEV_GUIDE.md).

   > **순수 PPO로 오래 이어 학습하지 마세요.** 이미 해 봤고 나빠졌습니다. `token_v1`에서 PPO 150만 스텝을 이어 가자 스토리 보스가 33/60에서 31/60으로, 초반 스토리가 29/40에서 24/40으로 떨어졌습니다([GOAL_AND_REQUIREMENTS.md](GOAL_AND_REQUIREMENTS.md) 40번 6절). 지는 판이 쌓이면서 할 줄 알던 것을 잊었습니다.

   권하는 방법은 새 서번트가 든 파티로 **끝까지 두어 보는 탐색**(`laplace/rollout_search.py`)이 이긴 판을 모으고, 지금 모델에서 크게 벗어나지 않게 묶어 두며(KL) 가르치는 것입니다. `laplace/boss_distill.py`가 그 방식이고 지금은 보스 12종에 맞춰져 있으므로, 새 서번트용으로는 파티와 전투를 뽑는 부분을 바꿔야 합니다.

   결과는 항상 아래 둘로 지금 모델과 비교합니다.

   ```powershell
   .\.venv\Scripts\python.exe -m laplace.eval --pool atlas_na_unseen --episodes 300 --seed-start 100 --model models/<새 모델>.zip
   .\.venv\Scripts\python.exe -m laplace.quest_eval --quest all_story --model models/<새 모델>.zip
   ```

2. **시바 (편성)**: 새 전투 모델로 덱을 싸우게 해서 배웁니다. `--policy`에 1번에서 고른 ONNX를 줍니다. 두 번 모읍니다. 두 번째에는 첫 번째 모델이 **고른 파티**가 들어가, 가장 좋아 보이는 파티를 너무 좋게 보는 버릇을 고칩니다. M4 Pro에서 한 번에 30분쯤 걸립니다.

   ```powershell
   .\.venv\Scripts\python.exe -m sheba.deck_net train --pool atlas_na_all --samples 36000 --n-eval 4 --early-prob 0.35 --carry-prob 0.8 --picks-of models/deck_net.onnx --calibrate 0.1 --policy models/fgo_sim_token_v1_best.onnx --seed 501 --dataset-out data/deck_dataset_r1.npz --save models/experiments/r1.pt --onnx models/experiments/r1.onnx --workers 11
   .\.venv\Scripts\python.exe -m sheba.deck_net train --pool atlas_na_all --samples 36000 --n-eval 4 --early-prob 0.35 --carry-prob 0.8 --picks-of models/experiments/r1.onnx --calibrate 0.1 --policy models/fgo_sim_token_v1_best.onnx --seed 777 --dataset-out data/deck_dataset_r2.npz --extra-dataset data/deck_dataset_r1.npz --save models/experiments/r2.pt --onnx models/experiments/r2.onnx --workers 11
   .\.venv\Scripts\python.exe -m sheba.deck_net compare models/deck_net.onnx models/experiments/r2.onnx --accounts 500 --policy models/fgo_sim_token_v1_best.onnx --seed 99 --workers 11
   ```

   마지막 줄은 학습에서 뺀 스토리 전투로 비교합니다. 나으면 `.pt`와 `.onnx`를 함께 바꿉니다.

3. **트리스메기스투스 (육성)**: 시바의 점수를 보고 배웁니다.

   ```powershell
   .\.venv\Scripts\python.exe -m trismegistus.train_v2 --ppo-steps 250000 --bench-fast 200 --bench-sheba 40
   ```

지금 모델보다 나쁘면 바꾸지 않습니다. 기준은 [MODEL_DEV_GUIDE.md](MODEL_DEV_GUIDE.md) 4장과 7장에 있습니다. 기존 파일을 덮어쓰기 전에 `models/archive/`에 옮겨 둡니다.

바꾸기로 했으면 앱의 `android/app/src/main/assets/ai`와 `decks`에 있는 ONNX도 새 것으로 바꾸고, 앱과 PC가 같은 값을 내는지 보는 자료를 다시 만듭니다.

```powershell
.\.venv\Scripts\python.exe -m harness.port_decks samples android/scripts/src/test/resources/decks
.\.venv\Scripts\python.exe -m harness.port_growth android/scripts/src/test/resources/growth
```

## 3단계: 확인과 배포

1. 서번트, 전투, 챕터의 수를 적어 둔 시험의 숫자를 새 수로 바꿉니다. 늘어난 만큼만 바꾸고, 줄었으면 이유부터 찾습니다.
   - PC: `test_simulator_fidelity.py`, `test_android_parity.py`, `test_story_db_and_classes.py`, `test_story_party.py`
   - 앱: `StoryFinderTest.kt`, `DeckParityTest.kt`
2. 시험: `.\.venv\Scripts\python.exe -m pytest -q`, `android` 폴더에서 `.\gradlew.bat spotlessCheck :scripts:test :app:testCiUnitTest :prefs:testCiUnitTest :laplace:testCiUnitTest`
3. APK: `android` 폴더에서 `.\gradlew.bat :laplace:assembleDebug`
4. 바뀐 것을 [PATCH_NOTES.md](PATCH_NOTES.md)에 적습니다.
5. 커밋과 푸시, 배포는 사람이 확인한 뒤에 합니다.

## 앱에서 받는 업데이트

데이터만 바뀐 때에는 APK를 새로 깔지 않아도 됩니다.

```powershell
.\.venv\Scripts\python.exe -m harness.game_data pack      # 앱의 파일을 묶음 하나로: dist/game-data (35MB쯤, git에 넣지 않음)
.\.venv\Scripts\python.exe -m harness.game_data publish   # GitHub 릴리스 `game-data`에 올림. 이때부터 모든 앱에 알림이 뜸
```

- **`publish`는 사용자가 하라고 한 때에만 합니다.** 올리는 순간 앱을 쓰는 모두에게 보입니다.
- `pack`은 달라진 것이 있을 때만 새 버전을 만듭니다. 앱에 보일 설명은 저절로 붙고(예: `서번트 3개 추가`), `--note`로 바꿀 수 있습니다. 버전은 앱에 든 `game_data.json`에도 적히므로 함께 커밋합니다.
- 앱은 작은 파일(`version.json`)만 확인하고 **`받기`를 눌렀을 때만** 묶음을 받습니다. 알림은 `내 계정`과 게임 위의 창에 뜹니다. 설정의 `게임 데이터`에서 바로 확인할 수도 있습니다.
- 받은 파일은 크기와 SHA-256을 맞춰 보고, 앱이 실제로 읽을 수 있는지 본 뒤에 바꿉니다. 하나라도 틀리면 쓰던 것을 그대로 씁니다. 스토리나 전투가 돌고 있으면 끝난 뒤에 바꿉니다.
- 버튼 그림과 숫자 그림은 코드와 짝이라 묶음에 넣지 않습니다. 새 APK로 줍니다.
- 모델도 묶음에 들어가지만, 입력의 크기가 바뀌면 옛 앱이 읽지 못합니다. 그때는 `harness/game_data.py`와 `GameDataStore.kt`의 `SCHEMA`를 함께 올립니다. 옛 앱에는 `새 버전의 앱이 필요합니다`가 뜹니다.
- `.github/workflows/game-data.yml`이 하루에 한 번 원본을 보고, 새것이 있으면 이슈를 하나 엽니다. `main`에 올라간 뒤부터 돕니다.

아무것도 올리지 않고 이 PC에서 해 보려면 `dist/game-data`에서 `python -m http.server 8099 --bind 127.0.0.1`을 켜고, `adb reverse tcp:8099 tcp:8099`를 한 다음, `:laplace:assembleDebug -PgameDataUrl=http://127.0.0.1:8099/`로 빌드합니다. 이 APK는 배포하지 않습니다.
