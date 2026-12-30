# harness: 앱의 데이터 만들기와 검사

게임은 안드로이드 앱(`android/`)이 혼자 합니다. PC에서 게임을 조작하던 파이썬 하네스는 2026-12-30에 지웠습니다.
이 폴더에 남은 파이썬은 세 가지 일만 합니다.

| 하는 일 | 파일 |
|---|---|
| 앱에 들어가는 데이터 만들기 | `game_data`, `missions`, `side_quests`, `story_battles`, `quest_row`, `battle_names`, `face_cache`, `mystic_codes`, `port_*`, `draw_ui`, `draw_circles` |
| 앱의 동작 검사 | `checks/`. `device`는 `checks play`가 에뮬레이터에 연결할 때만 씀 |
| 앱과 비교할 정답과 PC용 도구 | `mock_battle`, `growth`, `materials`, `story_party`, `party_plan`, `app_account`와 화면을 읽는 코드(`vision`, `battle_ocr`, `spirit_list` 등) |

- 게임을 조작하는 기능은 여기에 넣지 않습니다. 앱에 넣습니다.
- 새 파일을 만들거나 지우면 `tests/test_kept_modules.py`의 목록도 고칩니다.
- 좌표와 일부 그림은 [Fate-Grand-Automata](https://github.com/Fate-Grand-Automata/FGA)(MIT, `assets/LICENSE-FGA.txt`)에서 가져왔습니다.

## 앱의 데이터: `game_data`

```powershell
.\.venv\Scripts\python.exe -m harness.game_data status   # 원본이 바뀌었는지
.\.venv\Scripts\python.exe -m harness.game_data update   # 받아서 앱의 파일을 모두 다시 만들기
.\.venv\Scripts\python.exe -m harness.game_data pack     # 앱이 받을 묶음 하나로 만들기
```

순서와 확인할 것은 [`docs/GAME_UPDATE.md`](../docs/GAME_UPDATE.md)에 있습니다. `publish`는 사용자가 하라고 한 때에만 합니다.

`update`에 들어 있지 않아 필요할 때 따로 돌리는 것:

| 명령 | 만드는 것 |
|---|---|
| `python -m harness.port_buffs` | 버프 아이콘 |
| `python -m harness.port_codes` | 커맨드 코드(각인)의 그림과 이름. `chaldeas/data`가 있어야 함 |
| `python -m harness.draw_ui`, `python -m harness.draw_circles` | 앱 화면의 장식 |

## 앱에서 읽은 계정을 PC에서 쓰기

PC의 시뮬레이터와 모델 도구가 읽는 `roster.json`은 앱에서 내보낸 계정으로 만듭니다. 개인 정보라 git에는 올라가지 않습니다.

```powershell
.\.venv\Scripts\python.exe -m harness.app_account laplace-account.json my_roster.json
.\.venv\Scripts\python.exe -m harness.mock_battle camelot_gawain --roster my_roster.json   # 누가 싸울지, 누구를 먼저 키울지
```

- 앱의 설정에서 `계정 내보내기`를 누르면 파일이 나옵니다.
- 파일이 이미 있으면 멈춥니다. 바꾸려면 `--replace`를 붙입니다.
- 영기일람 화면 한 장이 어떻게 읽히는지는 `python -m harness.spirit_list a.png`로 봅니다. 먼저 `python -m harness.face_cache`로 그림을 받아야 합니다.

## 이상한 행동 찾기: `checks`

사람이 옆에서 보지 않아도 앱과 모델의 실수를 찾습니다. 찾기만 하고 고치지는 않습니다.

```powershell
.\.venv\Scripts\python.exe -m harness.checks play --minutes 30
.\.venv\Scripts\python.exe -m harness.checks log 기록.txt
.\.venv\Scripts\python.exe -m harness.checks missed --minutes 5
```

| 명령 | 하는 일 |
|---|---|
| `play` | 에뮬레이터에서 앱과 게임을 켜고 스토리를 돌린 뒤 기록을 검사함. `--apk`를 주면 그 앱을 먼저 설치 |
| `log` | 이미 있는 기록을 검사함. `adb logcat -v time`의 출력이나 앱의 `실행 기록`을 붙여 넣은 파일. `잘못`이 있으면 끝날 때 1을 돌려줌 |
| `missed` | 시뮬레이터에서 모델이 고른 것보다 나은 선택이 있었는지 찾음. PC의 코어를 두 개만 남기고 모두 씀 |

**`play`**
- 휴대폰에는 쓸 수 없습니다. 에뮬레이터만 받습니다.
- 지면 바로 앱을 끕니다. 그대로 두면 앱의 설정에 따라 성정석으로 소환할 수 있기 때문입니다. PC와 연결이 끊겨도 에뮬레이터 안에서 따로 지켜봅니다.
- 시작할 때는 정해진 자리를 차례로 누릅니다(1920x1080, 스토리 모드가 골라져 있어야 함). 앱의 화면이 바뀌면 `play.py`의 `START_*`를 고치세요.
- 기록, 멈춘 화면의 그림, 결과는 `debug_run_checks/날짜_시각/`에 남습니다. 계정 화면이 들어 있으므로 git에는 올라가지 않습니다.

**`log`가 보는 것**
- 아는 실수: 키우고 다음 스토리 전투에 안 씀, 거의 같은 점수로 파티를 바꿈, 두 파티를 왔다 갔다 함, 이길 줄 알았는데 짐, 웨이브마다 4턴 넘게 걸림, 찬 보구를 3턴째 안 씀, 여러 판 내내 안 쓰는 스킬, 웨이브 숫자가 거꾸로 감
- 모르는 실수: 90초 넘게 아무 일도 없음, 같은 줄이 4번 넘게 나옴, 앱이 스스로 적은 오류
- 끝에는 시간이 어디에 많이 갔는지도 나옵니다.

**`missed`가 하는 일**
- 모델이 전투 중에 고른 순간마다 다른 행동을 전부 해 보고, 그 뒤를 모델이 끝까지 여러 번(기본 8판) 두게 합니다. 무엇이 실수인지 미리 정해 두지 않습니다.
- 가장 나은 행동은 반쪽의 판으로 고르고, 얼마나 나은지는 나머지 반쪽으로 잽니다. 한쪽으로만 재면 운 좋은 행동이 늘 나아 보입니다.
- 전투의 종류(`--kinds`): `supports`(더블 서포터, 후열에 오베론), `front`(오베론이 앞줄), `story`(스토리 보스), `newbie`(약한 계정), `normal`, `farm`
- 한 번의 실수가 아니라, 여러 전투에서 되풀이되는 버릇만 알려 줍니다. 행동의 종류, 자리, 효과, 서번트마다 따로 셉니다.
- 시뮬레이터가 게임과 다른 점은 찾지 못합니다. 나온 버릇은 고치기 전에 더 많은 판으로 다시 재 보세요.

## 앱과 비교하기

앱과 PC가 같은 답을 내는지는 `android/scripts/src/test/resources`에 고정된 파일로 비교합니다. 코틀린 시험은 파이썬을 부르지 않습니다.

```powershell
.\.venv\Scripts\python.exe -m harness.port_decks samples android/scripts/src/test/resources/decks
.\.venv\Scripts\python.exe -m harness.port_growth android/scripts/src/test/resources/growth
```

화면 그림으로 만든 정답(`battle-hud`, `menus`, `account`)은 이미 만들어 둔 것을 그대로 씁니다. 그것을 만들던 코드는 PC 하네스와 함께 지웠습니다.
