# FGAgent 하네스

PC에서 ADB로 FGO 화면을 읽고 `/v1/decide`에 판단을 맡긴 뒤 탭하는 하네스입니다. 전투뿐 아니라 반복 파밍(`farm`), 스토리 진행(`story`),
메뉴 이동과 파티 전환(`menu`, `formation`), 자유 조작(`tap`, `swipe`, `back`, `screen`)도 지원합니다. 좌표, 템플릿, 시전 순서는
[Fate-Grand-Automata](https://github.com/Fate-Grand-Automata/FGA)(MIT, `assets/LICENSE-FGA.txt`)에서 가져왔습니다.
PC가 서버를 직접 호출하므로 `adb reverse`는 필요 없습니다.

## 시작하기

```powershell
Copy-Item harness/config.example.json harness_config.json   # 파티, 적, 게임 서버를 수정
.\.venv\Scripts\python.exe -m server.bridge_server                 # 별도 터미널
.\.venv\Scripts\python.exe -m harness check                 # 이름, 서버, 기기 확인
.\.venv\Scripts\python.exe -m harness plan                  # 전투 화면에서 계획만 출력, 탭 안 함
.\.venv\Scripts\python.exe -m harness run --execute         # 실제로 탭해서 전투 1회 진행
```

- 전투 **1턴 시작 화면**에서 실행하세요. 스킬 아이콘의 "사용 가능" 모습을 이때 기억합니다.
- `run`은 `--execute`가 없으면 `plan`과 같습니다. 중단은 `Ctrl+C`입니다.
- `run`은 전투 한 번만 진행합니다. 서포트 선택과 재출격까지 하려면 아래 `farm`을 쓰세요.
- 패배 화면에서는 아무것도 누르지 않고 멈춥니다.

## 반복 파밍: `farm`

```powershell
.\.venv\Scripts\python.exe -m harness farm                        # 현재 화면 이름만 출력, 탭 안 함
.\.venv\Scripts\python.exe -m harness farm --runs 5 --execute     # 5회 반복
.\.venv\Scripts\python.exe -m harness farm --runs 0 --execute --save-frames farm1   # AP가 떨어질 때까지, 화면 저장
```

서포트 선택 → 퀘스트 개시 → 전투 → 결과 → 친구 신청 거절 → 연속 출격을 반복합니다. **퀘스트 목록**이나 **서포트 선택 화면**에서
시작하세요. 목록에서 시작하면 맨 위 퀘스트를 고릅니다. 편성은 게임에 저장된 파티를 그대로 쓰므로 설정의 `party`, `waves`와 맞춰 두세요.

```json
"support": { "class_tab": "caster", "mode": "template", "template_path": "castoria.png", "ces": [910], "ces_mlb": true, "max_scrolls": 4, "max_refreshes": 3, "auto_backtrack": false, "use_bridge_recommend": true, "update_runtime_support_name": false },
"read_party_on_confirm": false,
"farm": { "runs": 1, "party": 0, "refill_apple": "none", "max_refills": 0, "decline_friend_request": true }
```

| 설정 | 뜻 |
|---|---|
| `quest` | 스토리 보스전이면 퀘스트 키(예: `"camelot_gawain"`). 서버가 보스의 스킬·특성·브레이크 효과까지 알고 계획함. `waves`를 생략하면 이 퀘스트의 적으로 채움. 다른 퀘스트로 갈 때는 지우거나 바꿀 것. `bridge.lookahead: true`(수읽기)는 보스전에서 이 값과 함께 쓸 때만 권장 |
| `support.class_tab` | `recommended`, `all`, `saber`, `archer`, `lancer`, `rider`, `caster`, `assassin`, `berserker`, `extra`, `mix`. `recommended`는 스토리 퀘스트의 `[추천]` 탭이고, 그 탭이 없는 퀘스트에서는 `all`로 처리 |
| `support.mode` | `first`: 첫 번째 서포트. `template`: `template_path` 그림과 같은 서포트를 스크롤과 목록 갱신으로 찾음 |
| `support.template_path` | **같은 기기**에서 `harness capture`로 찍은 화면에서 서번트 얼굴이나 예장을 잘라 낸 그림. 설정 파일 기준 경로 |
| `support.ces` | 이 중 하나를 낀 서포트만 고름. 개념예장 번호 목록, 예: `[910, 988]`(칼데아 티타임, 벨라리자). 비우면 가리지 않음. 그림을 자를 필요 없이 `harness_cache/`의 아이콘으로 찾고, `template`과 함께 쓰면 둘 다 맞아야 함. 확실하지 않으면 고르지 않고 다음 서포트를 봄 |
| `support.ces_mlb` | `true`면 `support.ces`의 예장이 최대 한계돌파(별 표시)여야 함 |
| `support.auto_backtrack` | `true`면 파티 확인 화면을 먼저 보고, 파티에 맞는 클래스의 서포트를 다시 고름. 아래 참고 |
| `support.use_bridge_recommend` | `true`(기본)면 `auto_backtrack`이 브리지 서버의 시뮬레이션 추천으로 클래스를 정함. `false`면 보구 색으로만 정함 |
| `support.update_runtime_support_name` | `true`면 서포트를 고른 뒤, 실행 중에만 `party`의 서포트 칸을 추천된 서번트로 바꿔 전투를 계획함. 기본 `false`. 아래 참고 |
| `read_party_on_confirm` | `true`면 퀘스트 개시 전에 파티 확인 화면에서 보구·어펜드 레벨을 읽어 설정값 대신 사용. 아래 참고 |
| `roster_path` | 파티 확인 화면을 읽을 때마다 내 서번트를 저장할 파일(예: `roster.json`). 설정 파일 기준 경로, 기본 `""`는 끔. [보유 서번트 목록](#보유-서번트-목록-roster) 참고 |
| `farm.runs` | 전투 횟수. 0은 무제한. `--runs`가 우선 |
| `recommended_party` | AI가 추천한 파티를 넣을 자리, 1~15 (기본 15). 이 파티는 묻지 않고 바꿈 |
| `farm.party` | 출격 전에 고를 파티, 1~15. 0은 게임에 떠 있는 파티(보통 마지막으로 출격한 파티)를 그대로 씀. 스토리에는 쓰지 않음 |
| `farm.refill_apple` | `none`, `bronze`, `silver`, `gold`, `cobalt`(AP 40을 회복하는 파란 사과). **`max_refills`도 1 이상이어야** 사용함 |
| `farm.max_refills` | 한 번 실행하는 동안 사과를 쓰는 최대 횟수 |
| `farm.decline_friend_request` | `false`면 친구 신청 화면에서 멈춤 |

파밍과 스토리에서 성정석과 영주는 쓰지 않습니다. 예외는 하나로, `policy.spend`에 `saint_quartz_summons`를 넣으면 스토리에서 진 뒤 **소환에만** 성정석을 씁니다(기본 꺼짐). AP 회복과 부활에는 어떤 설정으로도 쓰지 않습니다. 사과도 그림 색을 확인한 뒤에만 누르고, 예상과 다르면 멈춥니다.

### 파티 확인 화면 읽기

서번트 카드의 개념예장 위에 있는 막대는 약 2초마다 두 화면을 번갈아 보여 줍니다. 아이콘 색으로 구분합니다.

| 아이콘 | 예 | 뜻 |
|---|---|---|
| 노란색 | `7/10/1  2` | 액티브 스킬 1~3 레벨, 보구 레벨 |
| 하늘색·파란색 | `-/10/-/-/1` | 어펜드 스킬 1~5 레벨. `-`는 미해금(0) |

**`read_party_on_confirm: true`**: 퀘스트 개시를 누르기 전에 2.2초 간격으로 두 번 찍어 `np_levels`, `skill_levels`, `append2`, `append5`를 화면 값으로 바꿉니다.
설정 파일은 고치지 않습니다. 한쪽 화면을 놓치면 `party_read.max_frames`(기본 4)장까지 더 찍습니다. 간격은 `party_read.interval_s`입니다.
읽지 못했거나 두 번 읽은 값이 다르면 설정값을 그대로 씁니다. `skill_levels`를 비워 두면 서버가 모두 10/10/10으로 봅니다.

**얼마나 키운 서번트인지**: 전투가 시작될 때의 HP를 최대 HP로 보내고, 서버는 같은 비율로 ATK를 낮춥니다. 보내지 않으면 Lv.1 서번트도 만렙으로 계산합니다.

**`support.auto_backtrack: true`** (`farm`에서만, 실행당 한 번):

1. `class_tab`의 첫 번째 서포트를 임시로 골라 파티 확인 화면으로 갑니다. 이때 AP는 쓰지 않습니다.
2. 위와 같이 레벨을 읽고, 임시 서포트를 뺀 내 파티(이름, 예장, 스킬·보구·어펜드 레벨)와 설정의 `waves`를 브리지 서버의 `/v1/recommend-support`에 보내
   3턴 클리어에 가장 좋은 서포트의 클래스를 고릅니다(최대 60초). 읽지 못한 스킬 레벨은 보내지 않으며, 서버가 10/10/10으로 봅니다. 룰러·프리텐더 같은 엑스트라 클래스는 `extra` 탭입니다.
   서버가 꺼져 있거나 오류가 나거나 `SUPPORT` 표시를 찾지 못하면, 설정의 `party`에서 주력 딜러의 보구 색을 보고 정합니다.
   Buster는 `assassin`(빛의 코얀스카야), Arts는 `caster`(캐스토리아), Quick은 `caster`(스카디)입니다.
3. 임시 서포트의 클래스와 다르면 `돌아가기`를 누르고 그 클래스에서 다시 고릅니다. 같으면 그대로 출격합니다.
   돌아가지 못하면 잘못된 서포트로 출격하지 않고 멈춥니다.

- 주력 딜러는 `SUPPORT` 표시가 있는 칸을 빼고 앞에서부터 공격 보구를 가진 서번트입니다. 빛의 코얀스카야, 오베론, 룰러 스카디, 아라쉬는
  다른 딜러가 없을 때만 고릅니다. 아라쉬처럼 보구로 자신이 퇴장하는 서번트도 같고, 아군을 희생하는 진궁은 딜러로 봅니다. 딜러를 찾지 못하면 `class_tab`을 그대로 씁니다.
- 추천은 설정의 `waves`를 기준으로 하므로 실제 퀘스트와 맞춰 두세요.
- 추천된 서번트가 설정의 `party`에 적힌 서포트와 다르면 로그에 경고합니다. `update_runtime_support_name: true`면 서포트를 고른 뒤
  그 칸의 이름을 바꿔 전투를 계획합니다. 설정 파일은 고치지 않고, 보구·어펜드 레벨과 예장은 그 칸의 값을 그대로 씁니다.
  실제로 고른 서번트가 누구인지는 확인하지 않습니다. `template` 그림이 추천될 서번트일 때처럼 확실할 때만 켜세요.
- 서버를 `--api-key`로 켰다면 설정의 `bridge.api_key`에 같은 키를 넣으세요.
- **클래스 탭만 고릅니다.** `mode: "first"`면 그 탭의 첫 번째 서포트이므로 코얀스카야나 캐스토리아가 아닐 수 있습니다.
  `template`이면 그림도 그 클래스의 서포트여야 합니다. 아니면 `support_not_found`로 멈춥니다.
- 다시 고른 서포트의 레벨까지 읽으려면 `read_party_on_confirm`도 켜세요. 임시 서포트의 레벨은 버립니다.
- 연속 출격 뒤의 서포트 선택 화면에서 시작하면 파티 확인 없이 바로 전투가 시작되므로 임시로 고른 서포트로 싸웁니다. 퀘스트 목록에서 시작하세요.

## 보유 서번트 목록: `roster`

`trismegistus/orchestrator.py`와 `sheba/deck_builder.py --roster`가 읽는 `roster.json`을 관리합니다. 개인 정보라 git에는 올라가지 않습니다.

```powershell
.\.venv\Scripts\python.exe -m harness roster --init                                    # 설정의 party로 시작
.\.venv\Scripts\python.exe -m harness roster --file roster.json --add "euryale:lv70:np5:s10/10/10:a2=0:a5=1"
.\.venv\Scripts\python.exe -m harness roster --file roster.json --show
.\.venv\Scripts\python.exe -m harness roster --file roster.json --check-quest camelot_gawain   # FIGHT 또는 FARM_AND_LEVEL
```

- `--file`이 없으면 설정의 `roster_path`, 그것도 없으면 설정 파일 옆의 `roster.json`을 씁니다. `--file`이 있으면 `--init` 말고는 설정 파일이 필요 없습니다.
- `--add`는 적은 값만 바꿉니다. `lv`, `np`, `s`(스킬), `a2`, `a5`는 모두 생략할 수 있고 여러 번 쓸 수 있습니다.
- `--init`은 이미 있는 값을 덮어쓰지 않습니다. 설정에는 누가 서포트인지 없으므로, 빌린 서번트가 들어갔다면 파일에서 지우세요.
- **모르는 값은 비워 둡니다(`-`).** 판정할 때는 최대 레벨, 보구 1, 스킬 10/10/10으로 보므로, 채우지 않으면 승률이 실제보다 높게 나올 수 있습니다.
- 이름은 하나로 통일합니다(`koyan` → `Koyanskaya of Light`). 이름이 같은 다른 서번트가 있으면 도감 번호로 저장합니다(라이더 메두사 → `23`).

**자동 저장**: `roster_path`를 정하고 `read_party_on_confirm`이나 `support.auto_backtrack`을 켜면, 파티 확인 화면에서 읽은 보구·스킬·어펜드 레벨과
설정의 `ces`를 저장합니다. 이름과 예장은 화면이 아니라 설정의 `party`, `ces` 순서를 따르므로 실제 편성과 맞춰 두세요. 캐릭터 레벨은 이 화면에서 읽지 않습니다.
`SUPPORT` 표시가 있는 칸은 빼고, 그 표시를 찾지 못하면 저장하지 않습니다. 저장에 실패해도 경고만 남기고 계속 진행합니다.

### 게임에서 읽어 오기: `roster --scan`

보유 서번트의 레벨, 보구, 스킬, 어펜드 스킬(마력장전과 스킬 재장전), 종화·포우 개수, 개념예장의 종류, 레벨, 한계돌파, 그리고 QP, 사과와 소지 아이템 전부를 게임에서 읽어 `roster.json`에 저장합니다.

```powershell
.\.venv\Scripts\python.exe -m harness.face_cache                 # 처음 한 번: 공식 그림 약 4,000장을 harness_cache/에 저장
.\.venv\Scripts\python.exe -m harness roster --scan              # 무엇을 할지만 출력
.\.venv\Scripts\python.exe -m harness roster --scan --execute    # 실제로 읽고 저장. 약 15분
.\.venv\Scripts\python.exe -m harness roster --scan ces --execute    # 개념예장만(약 4분). servants는 9분, resources(QP·아이템)는 2분
.\.venv\Scripts\python.exe -m harness roster --scan changes --execute   # 전부 읽은 뒤로 바뀐 서번트만(약 2분)
```

- `changes`는 목록을 정렬해서 앞부분만 읽습니다. 레벨 순과 보구 순 목록은 1이 나오면 그 뒤가 전부 1이므로 멈추고, 새 서번트는 획득 순 목록에서 지난번에 본 카드(`_newest`)가 나올 때까지 읽습니다. `_newest`가 없는 예전 파일이면 그 목록만 한 번 끝까지 읽습니다. 레벨 1인 서번트의 스킬만 올린 경우와 종화·포우 개수는 전부 읽을 때만 반영됩니다. 정렬 설정은 읽고 나서 원래대로 돌려놓습니다.
- 저장된 계정과 다른 계정이 켜져 있으면(레벨이 있는 서번트의 3분의 1 넘게 없거나 레벨이 더 낮으면) 저장하지 않고 멈춥니다. 다른 계정은 `--file 다른파일.json`으로 따로 저장하세요. 예장이나 자원만 읽을 때는 이 확인을 하지 않습니다.

- 시작 화면은 터미널, 마이룸, 편성(파티 편성 포함), 강화 메뉴, 또는 거기서 연 목록이면 됩니다. 로그인 보상이나 처음 들어간 화면의 안내 창이 떠 있으면 닫고 시작합니다. 영기일람의 두 탭은 미리 **필터 없음**으로 맞추세요. 한 줄 8칸으로 바꾸는 것과 정렬은 알아서 하고, 서번트 정렬은 끝나면 `Lv.` 순으로 되돌립니다.
- 목록을 열고, 정렬하고, 스크롤하고, 닫기만 합니다. 누르기 전후로 화면 제목을 확인하고, 다르면 멈춥니다.
- 한 장이라도 빠졌거나, 확실하지 않거나, 두 화면에서 다르게 읽히면 **저장하지 않습니다**.
- 스캔하는 동안 PC에서 무거운 작업을 돌리면 에뮬레이터가 느려져 스크롤이 어긋날 수 있습니다.
- QP와 사과는 `_resources`, 아이템은 게임 순서대로 `_items`에 들어갑니다. 그림이 없는 새 아이템은 이름을 비워 둡니다.
- 밑줄로 시작하는 항목(`_materials`, `_unsupported_servants` 등)은 하네스용입니다. 모델 쪽 데이터에 없는 서번트는 `_unsupported_servants`에 들어갑니다.
- 개념예장은 모두 `_ces`에 들어가고, 시뮬레이터가 아는 16종은 가진 장수만큼 `ces`에도 들어갑니다. 풀돌 수치만 있는 예장(골든 스모 등)은 풀돌인 것만 셉니다. 시뮬레이터는 예장 레벨을 최대로 보고 계산하므로 실제보다 조금 강하게 나옵니다.
- 그림은 Atlas Academy의 한국 서버 자료이며 git에는 올라가지 않습니다. 새 서번트가 나오면 `face_cache`를 다시 실행하세요.

`--save-frames 폴더`를 붙이면 읽은 화면을 모두 남깁니다. 캡처 한 장만 읽어 보려면 `python -m harness.spirit_list a.png`를 쓰세요.

## 스토리 진행: `story`

```powershell
.\.venv\Scripts\python.exe -m harness story --execute             # 컷신은 SKIP
.\.venv\Scripts\python.exe -m harness story --execute --no-skip   # 대사를 한 줄씩 넘김
```

게임이 터미널, 지도, 퀘스트 목록에 붙이는 NEXT 표시를 따라 다음 스토리 퀘스트에 들어가 컷신, 서포트, 전투, 결과를 차례로 처리하고 다음 퀘스트로 넘어갑니다.
전투 중간에 나오는 컷신도 처리합니다. 한국 서버에서는 터미널의 공지와 처음 들어간 화면의 안내를 오른쪽 위 X로 닫고, "화면을 터치해 주세요"가 나오면 누릅니다. 표시가 안 보이면 목록을 넘기거나 뒤로 나가서 찾고, 그래도 없으면 멈춥니다 (`harness/story_menu.py`).

- 설정: `"story": { "skip_cutscenes": true, "max_steps": 200, "auto_pick_support": true, "auto_party": true }`. `max_steps`는 처리할 화면 수입니다.
- **전투마다 프렌드와 파티를 시바(파티 모델)가 골라 넣습니다.** 버튼을 누를 필요가 없습니다. 끄려면 `story.auto_party: false`.
  1. 퀘스트 목록에서 NEXT가 붙은 줄의 이름과 진행 화살표를 읽어 어느 전투인지 압니다 (`harness/quest_row.py`). 정해지지 않으면 그 퀘스트에서 가장 어려운 전투로 봅니다.
  2. 이 전투에 가장 좋은 5성 서번트들을 먼저 정한 뒤(1~3초), 서포트 목록에서 그만큼 좋은 프렌드를 찾습니다 (`harness/story_party.py`).
     전체 탭, 찾는 서번트가 가장 많은 클래스 탭, 게임이 유리하다고 표시한 클래스 탭 순서로, 탭마다 네 번까지 스크롤합니다(스토리 게스트만 보이는 화면은 세지 않음).
     점수가 1점 안쪽으로 가까운 프렌드가 보이면 바로 고르고, 없으면 본 프렌드마다 내 서번트와 함께 만든 파티를 비교해 가장 좋은 쪽으로 돌아갑니다.
     스토리 전투 70개를 실제 목록으로 견주면, 목록 전체에서 가장 좋은 프렌드보다 평균 1.1점 낮습니다(탭마다 두 화면만 볼 때는 8.8점).
  3. 파티 확인 화면에서 설정의 `recommended_party`(기본 15)로 바꾸고, 그 파티가 아니면 바꿔 넣은 뒤 출격합니다. **그 자리에 있던 파티는 사라집니다.** 다른 파티는 건드리지 않습니다.
  - **지금 파티가 비슷하게 좋으면 그대로 둡니다.** 새로 짠 파티의 예상 승률이 10%포인트 넘게 높을 때만 바꿉니다 (`story_party.KEEP_WITHIN`).
    마지막에 넣은 파티는 계정 파일의 `_story_party`에 적습니다. 모의전투 139번에서 파티를 바꾸는 일이 1부 40%에서 4%, 2부 64%에서 21%로 줄었고 승률은 같았습니다.
  - **고른 이유를 기록에 남깁니다.** 예: `프렌드: 멜뤼진 Lv.120. 예상 승률 100%, 점수 93.1점(승률, 턴 수, 생존)으로 10명 중 가장 높음. 다음 후보: ...`,
    `파티: 그대로 둠. 예상 승률이 지금 파티로는 60%, 새로 짜면 65%`. 예상 승률은 시바의 값이고 실제보다 높게 나옵니다.
  - 계정을 먼저 읽어 두어야 합니다 (`roster --scan`). 파티에 넣는 것은 한국 서버의 16:9 화면에서만 됩니다(휴대폰 앱은 긴 화면에서도 됩니다).
  - 퀘스트 이름을 모르거나, 정해진 서번트만 나갈 수 있는 전투이거나, 넣다가 예상과 다른 것이 보이면 기록을 남기고 게임에 있던 파티로 출격합니다.
  - 모의전투로 재면 시바가 고른 프렌드와 아래의 점수로 고른 프렌드의 승률은 차이가 없었습니다(1부 187전투 95.2% 대 94.7%, 2부 138전투 52.2% 대 52.9%).
- **전투를 모를 때의 서포트:** 게임이 클래스 탭에 붙이는 화살표(유리하면 주황 ↑, 불리하면 파란 ↓)를 보고, 유리한 클래스 두 탭과 전체 탭을 네 번까지 스크롤하며
  레벨, 별 수, 상성을 합친 점수가 가장 높은 서포트를 고릅니다 (`harness/support_pick.py`). 어느 전투인지 몰라도 됩니다.
  - 고른 서번트를 파티 확인 화면의 `SUPPORT` 자리에 넣고 레벨을 읽어 전투를 계획합니다. 설정의 `party`는 이번 실행에서만 바뀝니다.
  - 누구인지 알아보려면 `python -m harness.face_cache`로 받은 얼굴 그림이 필요합니다. 없으면 레벨과 화살표만 보고 고르고, 전투는 설정의 `party`로 계획합니다.
  - `support.mode: "template"`이나 `support.ces`로 원하는 서포트를 정해 두면 그쪽이 먼저입니다. `support.class_tab`은 스토리에서 이 두 가지와 함께 쓸 때만 봅니다.
  - 얼굴은 알아봤지만 시뮬레이터에 자료가 없는 서번트(지금은 10명)는 전투를 계획할 수 없어서, 비슷하게 강한 다른 서포트가 있으면 그쪽을 고릅니다.
  - 읽을 수 있는 서포트가 없으면 전처럼 첫 번째 서포트를 고릅니다.
  - 휴대폰 앱(Laplace)도 같은 규칙으로 고릅니다. 퀘스트 이름을 읽는 글자 파일은 `python -m harness.port_menus letters 앱의 assets/quests/letters.bin`으로,
    앱에 들어가는 얼굴 파일은 `python -m harness.port_menus faces faces.bin`으로 만들고, 새 서번트가 나오면
    앱 폴더의 `fgagent/faces.bin`에 새 파일을 넣어 바꿉니다. 예장과 표시 그림은 `python -m harness.port_menus pictures 앱의 assets/Kr`로 만듭니다.
- 반복 퀘스트가 두 번 연속 나오면 맨 위가 스토리 퀘스트가 아니라고 보고 멈춥니다. AP 설정은 `farm`과 같이 씁니다.
- **적 구성은 스스로 알아봅니다.** 웨이브를 처음 볼 때의 적 HP로 메인 스토리 1,195전투 중 어느 것인지 찾아, 적의 클래스, 차지, 브레이크, 다음 웨이브, 증원과
  필드를 서버에 보냅니다. 서버는 화면에 안 나오는 적의 ATK, 특성, 스킬도 압니다. 찾지 못하면 설정의 `waves`를 씁니다. 끄려면 `story.recognize_battles: false`.
  - 자료는 `harness/assets/story/war_장번호.json`입니다. 새 장이 나오면 `data/story_quests`를 받은 뒤 `python -m harness.story_battles`로 다시 만듭니다.
  - 적이 여섯 자리에 서는 전투(2부 7장)는 읽지 못합니다. 웨이브 2,102개 중 138개는 비슷한 전투가 여럿이라 하나로 정하지 못합니다.
- **파티도 화면에서 읽습니다.** 파티 확인 화면의 서번트, 예장, 마술예장으로 전투를 계획하므로 설정의 `party`와 달라도 됩니다 (`harness/party_cards.py`).
  확실하지 않은 자리는 설정과 나머지가 모두 같을 때만 설정의 서번트로 봅니다.
- 모르는 화면에서는 임의로 누르지 않습니다. `screen_timeout_s`의 세 배(기본 6분) 뒤에 멈추거나 아래 훅에 맡깁니다. `farm`은 `screen_timeout_s`입니다.
  스토리는 장이 끝나면 영상이 나오기 때문입니다. 후유키 끝의 영상은 1분 57초입니다.
- 파티 확인 화면에서 스킬 레벨을 읽지 못하면 계정에서 읽어 둔 레벨을 씁니다. 화면에서 읽힌 값이 있으면 그쪽을 믿습니다.

## 메뉴와 편성: `menu`, `formation`

```powershell
.\.venv\Scripts\python.exe -m harness menu formation --sub party_setup             # 누를 위치만 출력(1920x1080 기준), 탭 안 함
.\.venv\Scripts\python.exe -m harness menu enhance --sub servant_level --execute    # 실제로 탭
.\.venv\Scripts\python.exe -m harness formation --party-index 2 --execute           # 파티 3으로 전환(0부터 셈)
.\.venv\Scripts\python.exe -m harness formation --party-index 2 --mc-from 0 --mc-to 2 --execute   # 마술예장도 변경
```

정해진 위치를 순서대로 누르기만 하고 화면은 확인하지 않습니다. `menu`는 **터미널 화면**에서, `formation`은 **파티 편성 화면**이나
퀘스트 직전의 **파티 확인 화면**에서 시작하세요. `--execute`가 없으면 기기에 연결하지 않습니다.

| 메뉴 | `--sub` |
|---|---|
| `formation` | `party_setup`(파티 편성), `support_setup`(서포트 편성), `spirit_origin_list`(영기일람), `second_archive`(영기 보관실) |
| `enhance` | `servant_level`(서번트 강화), `servant_skill`(스킬 강화), `ce_enhance`(개념예장 강화), `servant_ascension`(영기재림) |
| `summon`, `shop`, `friend`, `my_room`, `terminal` | 없음 |

- 메뉴 위치와 마술예장 바꾸기는 한국 서버 1920x1080 화면에서 직접 눌러 확인했습니다. 목록의 앞 네 항목만 바로 열 수 있고, 보구 강화처럼
  스크롤해야 보이는 항목은 없습니다.
- `--mc-from`은 지금 장착한 마술예장, `--mc-to`는 바꿀 마술예장이 목록에서 몇 번째인지입니다(0부터).
- `--confirm`은 마지막에 결정 버튼도 누릅니다. **파티 확인 화면에서는 같은 자리가 `퀘스트 개시`라서 AP를 씁니다.**

코드에서는 한 줄로 부릅니다. 모두 `dry_run=True`를 받고, 누른 순서를 `MenuStep(action, point, label)` 목록으로 돌려줍니다.

```python
from harness.device import open_device
from harness.formation import apply_formation_preset, open_party_slot, plan_from_orchestrator
from harness.menus import enhance_servant_auto_embers, go_to_menu
from harness.summons import roll_fp_summon
from harness.vision import Frame, locations_for

device = open_device()
loc = locations_for(Frame(device.screenshot(), "Kr"))

go_to_menu(device, loc, "enhance", "servant_level")
enhance_servant_auto_embers(device, loc, rounds=3)   # 강화할 서번트를 고른 화면에서. 게임에 저장된 추천 조건의 종화와 QP를 씀. 결과 화면도 넘김
roll_fp_summon(device, loc, multis=5)                # 친구 포인트 소환 화면에서
open_party_slot(device, loc, 1, ce=True)             # 두 번째 칸의 예장 목록
apply_formation_preset(device, loc, plan_from_orchestrator(result, party_index=2))
```

- `roll_fp_summon`은 **성정석을 쓰지 않습니다.** 한 번에 10회, 2,000 포인트(하루 한 번은 무료)입니다. 배너, 확인 창, 소환 뒤의 남은 수에서 값을 세 번 확인하고,
  하나라도 다르거나 소지품이 가득 차면 `ScreenLost`로 멈춥니다. 결과 화면의 "계속해서" 버튼은 100회(20,000 포인트)일 수 있어 쓰지 않습니다.
- `apply_formation_preset`은 파티와 마술예장만 바꿉니다. 서번트와 예장은 놓지 않고 이름만 로그에 남깁니다. 놓으려면 아래의 `party`를 쓰세요.
- `clear_party=True`는 `파티 편집` 창을 여는 데까지만 합니다. 해제는 직접 하세요.

### AI가 고른 파티를 게임에 넣기: `party`

MENU 버튼이 있는 화면, 편성 메뉴, 파티 편성 화면, 또는 서포트를 고른 뒤 나오는 **파티 확인 화면**에서 시작합니다. 시뮬레이터로 그 퀘스트에 가장 좋은 파티를 고르고,
게임 목록에서 카드를 찾아 넣고 저장합니다. 퀘스트는 시작하지 않으므로 AP를 쓰지 않습니다. 한국 서버 전용입니다.

앱에서는 모의전 결과 아래의 **"게임의 파티 15에 넣기"** 버튼이 같은 일을 합니다. 휴대폰 앱에서는 게임 위의 ▶ → `파티 넣기`입니다.

```powershell
.\.venv\Scripts\python.exe -m harness party --quest camelot_gawain --friend "Oda Nobunaga" --max-cost 61   # 고르기만 함
.\.venv\Scripts\python.exe -m harness party --quest camelot_gawain --friend "Oda Nobunaga" --execute       # 파티 15에 넣기
```

- 파티 코스트 한도는 게임에서 읽고, 그 안에 드는 파티만 시험합니다. 서포트는 코스트가 0이고 항상 전열 한 자리를 차지합니다.
- 넣는 자리는 설정의 `recommended_party`(1~15, 기본 15)입니다. **이 파티는 비어 있지 않아도 묻지 않고 바꿉니다.** 앱에서는 설정 > 진행에서 바꿉니다.
- `--party-index`(0부터 셈)로 다른 파티를 고르면, 서번트가 있을 때 `--overwrite`를 줘야 바꿉니다.
- **달라진 자리만 바꿉니다.** 화면의 파티를 읽어, 넣을 서번트와 예장이 같은 줄(전열은 전열, 후열은 후열)에 이미 있으면 그대로 둡니다. 한 명만 다르면 30초쯤입니다.
  다음 경우에는 있던 서번트를 모두 빼고 다시 넣습니다: 누구인지 모르는 서번트나 예장이 있을 때, 읽은 파티의 코스트가 게임이 보여 주는 `TOTAL COST`와 다를 때,
  자리만 바꾸다가 예상과 다른 화면이 나왔을 때. 예장의 최대 돌파는 화면으로 확실하지 않아서, 스토리에서는 마지막에 넣은 파티의 기록과 비교합니다.
  레벨은 비교하지 않으므로 같은 서번트가 여러 장이면 이미 들어 있는 장이 남습니다.
- 게임이 보여 준 코스트 한도는 `roster.json`에 적어 두고, 다음 모의전부터 그 안에 드는 파티만 고릅니다.
- 서포트가 한 자리를 쓰므로, 여섯 명을 추천했으면 마지막 한 명은 넣지 않습니다.
- 게임은 `확인`을 눌러야 저장합니다. 그 전에 목록에 없는 카드, 다른 총 코스트처럼 예상과 다른 것이 보이면 `취소`로 원래대로 돌립니다.
  파티 확인 화면에서는 `확인`과 `퀘스트 개시`가 같은 자리라서 `취소` 버튼이 보일 때만 누릅니다. 이미 같은 파티면 저장할 것이 없어 누르지 않습니다.
- 같은 서번트가 여러 장이면 레벨로, 같은 예장이 여러 장이면 최대 돌파인지로 구분합니다. 계정을 읽은 뒤에 레벨이 바뀌었으면 다시 읽어야 합니다.
- 목록을 거르는 필터가 켜져 있으면 카드를 못 찾을 수 있습니다. 필터는 건드리지 않습니다.
- 서번트 한 명에 10~15초, 다섯 명을 새로 채우면 1분 반쯤 걸립니다.

도구로는 `get_party_limit`(한도 읽기) → `check_quest_readiness`(`max_cost`, `must_borrow`를 주고 고르기) → `set_party`(넣기) 순서입니다.

### 이름으로 화면 열기

도구 `open_screen`(`harness/screens.py`)은 메뉴의 어느 화면에서 시작하든 말한 화면까지 가서, 제목을 보고 도착했는지 확인합니다. 서번트 이름을 함께 주면 그 서번트까지 골라 둡니다.

```python
toolbox.call("open_screen", {"screen": "servant_level", "servant": "헤라클레스"})   # 서번트 강화 창에서 헤라클레스 고르기
```

- 갈 수 있는 곳: `terminal`, `formation`, `enhance`, `my_room`, `items`(소지 아이템), `spirit_origins`(영기일람),
  `servant_level`(서번트 강화), `servant_ascension`(영기재림), `servant_skill`(스킬 강화), `servant_append`(어펜드 스킬)
- **강화 버튼은 누르지 않습니다.** 필요한 재료가 보이는 화면까지만 갑니다.
- 이름은 영어, 별명, 도감 번호, 게임에 나오는 한국어 이름 모두 됩니다. 같은 이름이 여럿이면 "길가메시 캐스터"처럼 클래스를 붙입니다. `set_party`도 같습니다.
- 같은 서번트가 여러 장이면 레벨이 가장 높은 카드를 고릅니다. 이때 목록의 정렬을 잠깐 바꿨다가 원래대로 돌립니다. 그래서 40초쯤 걸립니다.
- 전투, 서포트, 파티 확인 화면에서는 누르지 않고 거절합니다. 한국 서버의 16:9 화면 전용입니다.

### 요일 퀘스트 열기

도구 `open_daily_quest`(`harness/daily_quests.py`)는 터미널 → 칼데아 게이트 → 요일 퀘스트로 가서 종화, 수련장, 보물창고 퀘스트를 찾아 **서포트 선택 화면까지**
엽니다. 난이도를 빼면 가장 어려운 것을 고릅니다. AP는 출격할 때 쓰이므로 여기까지는 아무것도 쓰지 않습니다. 이어서 `run_farm`을 부르면 그대로
돕니다. 퀘스트 이름은 캠페인마다 바뀌므로 띠의 색, 직업 그림, 추천 레벨로 구분합니다. 한국 서버 전용입니다.

### 스토리에서 진 뒤 이어 가기: `story.max_defeats`

스토리 전투에서 지면 `harness/story_run.py`가 **트리스메기스투스에게 묻기 → 철수 → 키우거나 요일 퀘스트로 모으기 → 같은 전투에 다시 도전**을 합니다.
휴대폰 앱의 스토리 모드도 같습니다 (`fgagent/growth/Comeback.kt`).

- `story.max_defeats`(기본 5): 한 전투에서 다시 도전하는 횟수. 0이면 전처럼 진 화면에서 멈춥니다.
- 종화와 QP는 `policy.spend`에 있어야 쓰고, 둘 중 하나라도 없으면 요일 퀘스트도 돌지 않습니다. 앱에서는 설정 > "AI가 종화와 QP 쓰기"입니다.
- 영기재림, 스킬 강화, 수련장은 `materials`와 `qp`가 있어야 합니다. 앱에서는 설정 > "AI가 강화 재료 쓰기"입니다. 전승결정이 드는 스킬 10레벨은 올리지 않습니다.
- 강화하기 전에 게임이 보여 주는 QP가 재료 표의 값과 같은지 보고, 다르면 아무것도 쓰지 않습니다. 끝나면 QP가 꼭 그만큼 줄었는지 확인합니다.
- 키울 수 없어도 예상 승률이 50% 이상이면 그대로 다시 도전합니다.
- 한 번 진 전투에서는 파티를 그대로 두지 않고 언제나 가장 좋은 파티로 갑니다.
- 계정 파일의 레벨이 게임과 다르면 서번트를 다시 읽고 다시 묻습니다.
- 묻자마자 멈출 상황이면(`not_allowed`, `too_hard`) 철수하지 않습니다. 진 화면이 남아 있어 부활할지 직접 고를 수 있습니다.
- 진 화면에서는 `철수하기`를 직접 누른 뒤에 나온 창에서만 확인을 누릅니다. 이미 다른 창이 떠 있으면 아무것도 누르지 않고 멈춥니다.
- 다음이면 진 화면을 그대로 둡니다: 어느 전투인지 모를 때, 서번트가 정해진 전투, `story.auto_party`가 꺼져 있을 때, 계정을 읽지 않았을 때, 한국 서버가 아닐 때(PC는 16:9가 아닐 때도).

| 멈춘 이유 | 뜻 |
|---|---|
| `defeated` | 위의 경우이거나 횟수를 다 씀 |
| `not_allowed` | 키우면 나아지지만 종화, QP, 재료를 허락하지 않음 |
| `too_hard` | 지금 할 수 있는 강화로는 나아지지 않음 |
| `raise_failed` | 강화했는데 그대로임 |
| `no_daily_quest` | 모을 요일 퀘스트가 없음 |

**소환**은 키울 방법이 더 없을 때만 합니다. 트리스메기스투스는 소환을 모르기 때문입니다. 한 전투에 세 번까지입니다.

- 프렌드 포인트(`friend_points`): 한 번에 10회씩 최대 다섯 번. PC에서는 `policy.spend`의 기본값에 들어 있어 **켜져 있고**, 앱에서는 설정에서 켜야 합니다.
- 성정석(`saint_quartz_summons`, 기본 꺼짐): 배너마다 "소지상황" 화면에서 픽업 서번트의 도감 번호를 읽고, 시바가 이 전투의 승률을 1%p 넘게 올린다고 본 서번트가
  픽업 중일 때만 그 배너에서 11회 소환합니다. 30개보다 적거나 도움이 될 픽업이 없으면 쓰지 않습니다.
- 소환한 뒤에는 새 서번트와 종화 수를 읽고 다시 묻습니다.
- 다른 규칙으로 고르려면 `StoryRun(choose=...)`를 씁니다. 모델의 답과 허락된 소환 목록을 받아 다음 할 일을 돌려줍니다.

### 싸울지, 키울지, 모을지 묻기: `next_growth_step`

도구 `next_growth_step`(`harness/growth.py`)은 목표 전투와 `roster.json`을 보고 트리스메기스투스(`models/trismegistus_mlp_v1.onnx`)에게 다음 할 일을 묻습니다.
시바(`deck_net.onnx`)가 낸 지금의 예상 승률과, 후보 12명을 한 명씩 키웠을 때의 예상 승률이 함께 들어갑니다. 1초쯤 걸리고 게임은 건드리지 않습니다.

| 답 | 이어서 부를 도구 (`calls`) |
|---|---|
| `FIGHT` | `advance_story` |
| `LEVEL_UP` | `open_screen(servant_level)` → `enhance_servant_embers(rounds=1)`. 레벨이 상한이면 `ascend_servant` |
| `SKILL_UP` | `raise_skill`. 지금 재료로 올릴 수 있는 스킬 가운데 가장 도움이 되는 것 |
| `FARM_EMBER`, `FARM_QP`, `FARM_MAT` | `open_daily_quest` → `run_farm(runs=1)`. 닫힌 수련장이면 다음으로 필요한 클래스를 엶 |

- `run=true`를 주면 그 도구들을 실제로 부릅니다. 종화와 QP는 `policy.spend`에 있어야 쓰고, 키워도 예상 승률이 1%p 넘게 오르지 않으면 쓰지 않습니다.
- 영기재림과 스킬에 드는 재료는 `data/servant_rankup_mats.json`에서 읽어 계정의 아이템 수와 비교합니다(`harness/materials.py`). 다 있을 때만 추천하고, 모자란 것이
  수련장에서 나오면 그 클래스를 `FARM_MAT`으로 알려 줍니다. 아이템을 한 번도 읽지 않은 계정에는 추천하지 않습니다.
- `losses`는 **누군가를 키운 뒤** 진 횟수입니다. 3 이상이면 모델이 싸우라고 답하지 않으므로, 키우고 나면 0으로 되돌려야 합니다.
- `raise_skill`과 `ascend_servant`는 `roster.json`도 고칩니다. 종화로 키우거나 파밍한 뒤에는 `scan_account`를 다시 부르세요. 종화 수만 세려면 `parts=["embers"]`입니다.
- 모의전 화면에도 같은 답이 "트리스메기스투스가 고른 다음 할 일"로 나옵니다. 휴대폰 앱은 `fgagent/growth`가 같은 계산을 합니다.

## 컨트롤러 앱: `app`

FGA처럼 **게임 위에 뜨는 버튼**에서 시작하고 멈춥니다. 계정, 모의전, 설정처럼 게임 밖에서 하는 일은 앱 화면에서 합니다.

```powershell
.\.venv\Scripts\python.exe -m harness.app                # 게임 위의 버튼과 http://127.0.0.1:8770
.\.venv\Scripts\python.exe -m harness.app --no-overlay   # 버튼 없이 앱 화면만
.\.venv\Scripts\python.exe -m harness.app --lan          # 같은 공유기의 휴대폰에서도 앱 화면을 봄. 키가 들어간 주소를 출력
```

**게임 위의 버튼** (`harness/overlay.py`)
- 에뮬레이터 창의 왼쪽 아래에 뜨고 창을 따라다닙니다. 끌어서 옮길 수 있고, 오른쪽 클릭하면 제자리로 돌리거나 끝낼 수 있습니다.
- 누르면 할 일(반복 파밍, 지금 전투, 스토리), 반복 횟수, 사과, 정지 조건을 정하고 시작합니다.
- 실행 중에는 `1/2판`, `2웨이브 3턴`처럼 진행 상황을 보여 줍니다. 한 번 누르면 "멈추기"가 나오고, 그것을 눌러야 멈춥니다. 끝나면 이유를 알려 줍니다.
- 에뮬레이터 바로 위에만 있으므로, 다른 창이 에뮬레이터를 덮으면 버튼도 가려집니다. 하네스는 에뮬레이터 안의 화면을 찍으므로 버튼이 인식을 방해하지 않습니다.
- 창을 따라다니는 기능은 Windows의 MuMu, LDPlayer, BlueStacks, Nox, MEmu용입니다. 실제로 확인한 것은 MuMu뿐입니다. 창을 찾지 못하면 모니터 왼쪽 아래에 뜹니다.

| 앱 화면 | 하는 일 |
|---|---|
| 내 계정 | `roster.json`의 서번트, 개념예장, 아이템을 클래스, 등급, 정렬로 보기. 게임에서 계정 읽기 |
| 모의전 | 내 서번트로 챕터 보스나 메인 스토리 전투(1,195개)를 이길 수 있는지, 아니면 누구부터 키울지 |
| 설정 | 서포트와 진행 방식. 접어 둔 "고급"에 딜레이, 판단 방식, 서포트 찾기, 실행 기록. 바꾸면 바로 `harness_config.json`에 저장 |

`bridge.enabled`, `policy.spend`, `policy.apples`처럼 거의 바꾸지 않는 것은 설정 파일에만 있습니다.

- 화면(`harness/ui/`)은 JSON API(`harness/app.py`의 `App`)만 부릅니다. `App`은 HTTP를 모르므로 다른 껍데기에서도 같은 화면을 쓸 수 있습니다.
- **시작을 누르면 실제로 터치합니다.** 하네스를 따로 실행한 프로그램으로 돌리며, 한 번에 하나만 돕니다.
- `bridge.enabled`가 `true`인데 모델 서버가 꺼져 있으면 `server/bridge_server.py`를 함께 켭니다(약 1초). 이때 쓸 모델은 `bridge.model`이고 기본은 v9입니다. 파일만 바꿔 적으면 다른 모델로 싸웁니다. 켜지 못하면 화면에 알리고 정해진 규칙으로 싸웁니다.
  이때는 스킬을 쓰지 않습니다. 이미 켜져 있는 서버는 그대로 쓰고, 앱을 끌 때도 직접 켠 서버만 끕니다.
- `--lan`은 암호화되지 않습니다. 믿을 수 있는 네트워크에서만 쓰세요. 휴대폰 브라우저의 화면에는 시작 버튼이 없습니다.
- 휴대폰 앱(Laplace)도 이 화면을 그대로 씁니다. `harness/ui`를 고친 뒤에는 `python -m harness.port_ui android/app/src/main/assets/laplace`로 복사하고 앱을 다시 빌드하세요.
- 휴대폰 앱은 PC와 연결하지 않습니다. 계정은 게임에서 직접 읽고, 파티 추천은 앱에 든 `deck_net.onnx`로 계산합니다. 새 서번트가 나오거나 시뮬레이터, `sheba/deck_net.py`,
  `sheba/deck_builder.py`가 바뀌면 앱이 쓰는 자료를 다시 만들고 앱을 빌드하세요.

```powershell
.\.venv\Scripts\python.exe -m harness.port_account assets android/app/src/main/assets   # 이름, 얼굴, 아이템 그림
.\.venv\Scripts\python.exe -m harness.port_decks assets android/app/src/main/assets     # 서번트, 예장, 스토리 적의 수치
```

- `port_account samples`와 `port_decks samples`는 비교 시험에 쓰는 자료를 만듭니다. 앱이 파이썬과 같은 값을 내는지 `AccountParityTest`와 `DeckParityTest`가 확인합니다.
- `port_growth android/scripts/src/test/resources/growth`는 트리스메기스투스용 비교 자료를 만들고, `GrowthParityTest`가 확인합니다.

### 딜레이

```json
"delays": { "multiplier": 1.0, "before_turn": 0.5, "skill_target": 0.5, "before_cards": 2.0, "after_order_change": 1.0, "master_menu": 1.5, "servant_details": 0.25, "navigation": 2.0, "poll": 0.3 }
```

단위는 초이고, FGA에 같은 항목이 있으면 그 기본값을 씁니다. 화면이 느려 누르는 것이 빗나가면 늘리세요. `multiplier`(0.5~2)는 따로 설정이 없는
대기까지 모두 곱합니다. 파티 화면의 깜빡이는 글자를 읽는 간격(`party_read.interval_s`)과, `menu`·`formation` 명령 및 같은 일을 하는 도구의
대기에는 적용되지 않습니다.

## 안전 규칙: `policy`

파밍, 스토리, 메뉴, 도구 호출, 자유 조작까지 모든 탭은 기기로 가기 전에 `policy.py`를 거칩니다.

**설정으로도 풀 수 없는 것**: 소환이 아닌 곳에 성정석 쓰기, 과금, 매각, 성배, 전승결정, 컨티뉴.

- 전투에서 진 화면에서는 `철수하기`만 누를 수 있습니다.
- AP 회복 목록에서는 허용한 사과, 그 사과의 확인 버튼, 스크롤, 닫기만 누를 수 있습니다. 성정석 줄은 언제나 막힙니다.
- `policy.spend`의 `saint_quartz_summons`는 성정석을 **소환에만** 쓰게 허락하는 옵션이고 기본은 꺼짐입니다. 켜면 `roll_quartz_summon`과 스토리 모드가 11회 소환(30개)을 할 수 있습니다.
- 다른 화면은 막지 않으므로, 누르는 쪽도 화면을 확인해야 합니다.

**직접 정하는 것**

```json
"policy": { "spend": ["ap", "friend_points"], "apples": ["bronze", "silver", "gold", "cobalt"], "keep_apples": { "gold": 100 }, "stop_on": ["bond10"] }
```

| 설정 | 뜻 |
|---|---|
| `policy.spend` | 써도 되는 것: `ap`, `friend_points`, `embers`(종화), `qp`, `materials`(영기재림과 스킬 재료), `saint_quartz_summons`. 기본값은 앞의 두 개라서 종화 강화는 `embers`와 `qp`를 더해야 실행됨 |
| `policy.apples` | 먹어도 되는 사과. `farm.max_refills`가 0이면 여기에 있어도 쓰지 않음 |
| `policy.keep_apples` | 종류별로 남겨 둘 사과 수. 먹기 직전에 AP 회복 목록에서 남은 수를 읽어, 그 수까지만 쓰고 멈춤(`apples_kept`). 숫자를 확실히 읽지 못하면 먹지 않음. 한국 서버 화면만 읽을 수 있음 |
| `policy.stop_on` | 이 일이 생기면 그 전투의 보상까지 받고 멈춤: `bond10`(인연 10 달성), `new_ce`(처음 얻은 예장), `first_reward`(첫 클리어 보상) |

## 멈추는 경우

패배(`defeated`), AP 부족(`out_of_ap`), 소지품 가득 참, 서포트 없음, 모르는 화면, 같은 화면에서 진행되지 않을 때 멈추고 이유를 출력합니다.
접속 오류 화면에서는 재시도를 누릅니다.

`farm`과 `story`는 모르는 화면이 두 번 연속 보이면 `unknown_screens/unknown_날짜_시각_모드.png`로 저장하고 경로를 로그에 남깁니다.
같은 화면이 이어지는 동안에는 한 장만 저장하고, 끝내 멈추면 그 파일을 마지막 화면으로 바꿉니다. 전투 중에는 공격 연출과 구분하려고 30초 뒤에 저장합니다.
`TIPS` 로딩 화면과 전투 앞의 까만 `BATTLE 1/3` 화면은 알아보고 기다립니다. 저장 폴더는 설정의 `save_unknown_dir`(설정 파일 기준 경로)로 바꾸고, `""`이면 저장하지 않습니다.

`--save-frames DIR`은 새 화면마다 `nav_XXX_이름.png`를, 전투마다 `battle_XX/`를 저장합니다.

## 자유 조작: `screen`, `tap`, `swipe`, `back`

VLM/LLM 에이전트나 사람이 처음 보는 화면을 직접 조작할 때 씁니다. **`--execute` 없이 바로 실행됩니다.**

```powershell
.\.venv\Scripts\python.exe -m harness screen now.png                      # 0~1000 격자를 그려 저장, 화면 이름 출력
.\.venv\Scripts\python.exe -m harness tap 960 540                         # 픽셀 좌표
.\.venv\Scripts\python.exe -m harness tap 500 500 --norm                  # 화면 전체를 0~1000으로 본 좌표
.\.venv\Scripts\python.exe -m harness swipe 500 800 500 200 --norm --ms 600
.\.venv\Scripts\python.exe -m harness back                                # Android 뒤로 가기
```

`screen`의 격자 숫자는 `--norm` 좌표와 같습니다(`--no-grid`로 끔). `inspect`의 격자는 설정용 스크립트 좌표라서 다릅니다.
화면 밖 좌표는 거부합니다.

### 모르는 화면을 에이전트에 맡기기

`navigator.py`를 고치지 않고 `UnknownScreenHandler`를 넘기면 됩니다. 화면을 처리했으면 `True`, 아니면 `False`를 돌려줍니다.

```python
from harness.config import load_config
from harness.device import open_device
from harness.executor import Executor
from harness.geometry import norm_to_screen
from harness.navigator import Navigator

def ask_vlm(frame, device) -> bool:          # frame.bgr: 기기 픽셀 그대로의 화면
    h, w = frame.bgr.shape[:2]
    x, y = my_model(frame.bgr)               # 0~1000 좌표를 돌려주는 모델
    device.tap(*norm_to_screen(x, y, w, h))  # swipe, back도 가능
    return True

cfg = load_config("harness_config.json")
print(Navigator(cfg, Executor(open_device(), cfg), "story", on_unknown=ask_vlm).run())
```

모르는 화면이 5초(전투 중에는 30초) 이어지면 부르고, 계속 모르는 화면이면 다시 부릅니다. 이 훅에는 성정석 사용을 막는 장치가 없으니
모델 쪽에서 막아야 합니다. 패배, AP 부족, 접속 오류 화면은 훅에 넘기지 않습니다.

## 기기 연결

`check`가 adb, 기기, 화면을 차례로 확인하고 문제와 해결 방법을 알려 줍니다.

- **adb**: SDK, PATH, `C:\platform-tools`, MuMu, LDPlayer, BlueStacks, Nox 설치 폴더 순으로 찾습니다. 못 찾으면 설정의
  `adb_path`에 실행 파일이나 폴더를 적으세요.
- **기기**: 연결된 기기가 없으면 에뮬레이터 포트(MuMu 16384·7555, LDPlayer/BlueStacks 5555, Nox 62001 등)에 자동으로
  연결합니다. 같은 에뮬레이터가 여러 포트로 잡혀도 한 대로 셉니다.
- **`--auto-connect`** (`check`, `plan`, `run`, `farm`, `story`와 자유 조작): 이미 연결된 기기가 있어도 에뮬레이터를 찾아 우선 사용합니다.
- 기기가 여러 대이거나 포트가 특이하면 `adb_serial`에 `"127.0.0.1:16384"`처럼 적으세요.

## 로그

```powershell
.\.venv\Scripts\python.exe -m harness --log-level quiet run --execute
.\.venv\Scripts\python.exe -m harness --json-log farm --runs 5 --execute
```

`--log-level`이 없으면 설정의 `log_level`(기본 `normal`)을 씁니다. 두 옵션 모두 명령 앞뒤 어디에 적어도 됩니다.

| 단계 | 내용 |
|---|---|
| `quiet` | 턴마다 한 줄, 전투 종료, 오류. 경고는 나오지 않음 |
| `normal` | 턴 시작 상태(적 HP, NP, 스타), 스킬과 카드 계획, 안내와 경고 |
| `verbose` | 위 내용에 시각, 화면 전환, 숫자 인식 결과, 쿨타임, 버프, 읽은 카드, 실행한 행동을 추가 |

```text
[T1 W1/3] arcueid S2, koyan S1(arcueid) -> ★NP(arcueid), C3, C4 (lookahead 87ms)

[Turn 1 | Wave 1/3] Enemies: 13,364 / 12,575 / 12,948 | NP: 0% / 0% / 10% | Stars: 0
  Skills: arcueid S2, koyan S1 -> arcueid [Lookahead 43ms]
  Cards: ★arcueid NP -> koyan B -> arcueid A [Lookahead 44ms]
```

`C3`은 왼쪽에서 세 번째 카드, `?`는 읽지 못한 값, `down`은 쓰러진 적입니다. 시간은 서버가 계산한 시간이고 `quiet`에서는 그 턴의 합계입니다.
`Fallback`은 서버의 답을 쓰지 못했다는 뜻이며 뒤에 이유가 붙습니다.

**`--json-log`**: stdout에 한 줄에 하나씩 JSON 객체만 출력합니다(ASCII). 모든 줄에 `event`와 `ts`(유닉스 시각)가 있습니다. 번호(`*_idx`, `slot`)는
`/v1/decide`처럼 0부터, `turn`과 `wave`는 1부터 셉니다.

| `event` | 내용 |
|---|---|
| `screen` | 전투 밖 화면이 바뀜(`farm`, `story`): `name`, `step` |
| `turn_state` | 턴 시작 상태: `enemies`, `party`, `stars`, `target_idx`, `master_cooldowns`. 읽지 못한 값은 `null` |
| `plan` | `phase`(`skills`, `cards`, `plan` 명령은 `preview`), `source`(`lookahead`, `policy`, `fallback`), `latency_ms`, `actions`. `fallback`이면 `reason` |
| `action` | 지금 누르는 행동 하나. 사람이 읽을 `text` 포함 |
| `battle_end` | `outcome`, `turns`, `fallback_turns`, `battle`(`farm`, `story`의 전투 번호) |
| `error` | 실행을 멈춘 오류: `type`, `message` |
| `log` | 그 밖의 안내와 경고, 명령이 출력한 글: `level`, `message` |

이벤트는 단계와 상관없이 모두 나옵니다. `--log-level`은 `log`의 양만 정하고, `verbose`는 `turn_state.detail`과 `hand`(읽은 카드)를 추가합니다.

## 문제 확인용 기록

```powershell
.\.venv\Scripts\python.exe -m harness plan --save-frames debug
.\.venv\Scripts\python.exe -m harness run --execute --save-frames debug
```

| 파일 | 내용 |
|---|---|
| `turn_XX_battle.png`, `_peek.png`, `_cards.png` | 인식에 쓴 원본 화면. 같은 턴에 다시 읽으면 `battle2`처럼 번호가 붙음 |
| `turn_XX_*_overlay.png` | 카드 색·주인·상성, 스킬, 적 게이지, 숫자 영역과 읽은 값을 표시한 화면. `?`는 인식 실패 |
| `turn_XX_lost.png` | 예상한 화면이 돌아오지 않아 멈췄을 때의 마지막 화면 |
| `turn_XX.json` | 인식 결과, `/v1/decide` 요청과 응답 원문, 실행한 행동 |

같은 폴더를 다시 쓰면 덮어쓰므로 전투마다 다른 폴더를 쓰세요.

## 턴 진행

1. 웨이브, 서번트 교체, 스킬 상태를 읽습니다. 처음 보는 서번트는 상세 창을 열어 카드 얼굴을 저장합니다.
2. 스킬을 계획하기 전에 카드를 미리 읽습니다. 방법은 아래 두 설정으로 정합니다.
3. 스킬을 실행합니다. 오더체인지 뒤에는 화면을 다시 읽고 다시 요청합니다(턴당 최대 3회 요청).
4. `Attack` 후 카드 화면을 다시 읽고, `cards_only`로 카드 3장을 받아 누릅니다.

| `mini_card_peek` | `read_cards_first` | 미리 읽는 방법 |
|---|---|---|
| `false`(기본) | `true`(기본) | `Attack`을 눌러 읽고 돌아옴 |
| `true` | `true` | `Attack` 버튼 위의 작은 카드를 읽고, 못 읽으면 `Attack`을 눌러 읽음 |
| `true` | `false` | 작은 카드만 읽음. 못 읽으면 카드 없이 스킬을 계획 |
| `false` | `false` | 미리 읽지 않음 |

작은 카드에서는 색과 주인만 읽습니다. 보구 사용 가능 여부는 NP 숫자(100% 이상)로 판단하고, 상성과 스턴은 카드 화면에서만 읽습니다.
한국 서버 16:9 화면에서만 확인했습니다.

마스터 스킬이나 오더체인지가 실패하면(스토리 전용 마술예장 등) 경고를 남기고, 그 전투가 끝날 때까지 마스터 스킬을 쓰지 않습니다.
서버에는 쿨타임을 `[99, 99, 99]`로 보냅니다.

서버 오류, 타임아웃, 잘못된 응답이면 그 턴의 남은 스킬은 건너뜁니다. 카드는 보구 → 상성 → B > A > Q 순으로 고릅니다.
스턴이나 인식 실패로 5장을 다 알 수 없을 때도 카드는 이 방식으로 고릅니다.
예상한 화면이 돌아오지 않으면 임의로 누르지 않고 멈춥니다.

## 화면에서 읽는 것

| 값 | 방법 |
|---|---|
| 카드 색·주인·상성·스턴, 보구 사용 가능, 스킬 사용 가능, 웨이브 변화 | 자동 |
| 아군 HP·NP%, 적 HP, 스타, 웨이브 번호 | 자동(한국 서버 글꼴). 가려져서 확실하지 않으면 추측하지 않고, 아래에서 학습한 영역이 있으면 그 값을, 없으면 기본값을 사용 |
| 카드별 크리율 | 숫자 학습 후 사용. 그전에는 기본값 전송 |
| 적 남은 브레이크, 차지, 현재 타겟 | 자동. 가려져서 확실하지 않으면 마지막 값과 턴 수로 추정 |
| 적 클래스, 최대 HP, 브레이크별 HP | 설정의 `waves` (화면 **왼쪽 적부터** 순서대로). 화면에 적이 더 많으면 경고를 남기고 자동으로 추가함. HP는 읽은 값, 클래스는 그 웨이브 첫 번째 적과 같다고 가정 |
| 아직 열리지 않은 스킬 | 자동. 그 자리에 아이콘이 없으면 쿨타임 99로 보내고 누르지 않음 |
| 마스터 스킬 쿨타임 | 사용 기록으로 추정 |

`visual_gauges: false`로 적 게이지 인식을 끄면 설정과 턴 수만 사용합니다.

### 숫자 학습

한국 서버의 HP, NP%, 스타, 웨이브는 `battle_ocr.py`가 학습 없이 읽습니다. 스타는 괄호 안의 `TOTAL`, 즉 이번 턴에 쓸 수 있는
개수입니다. 16:9 화면(720p~4K)에서 맞췄고, 더 넓은 화면의 아군 HP·NP와 스타 위치는 아직 실제 화면으로 확인하지 않았습니다.
`inspect`로 읽는 위치와 값을 볼 수 있습니다.

카드별 크리율, 또는 다른 서버의 숫자는 위치와 글꼴을 직접 알려줘야 합니다.

```powershell
.\.venv\Scripts\python.exe -m harness capture battle.png
.\.venv\Scripts\python.exe -m harness inspect grid.png --screenshot battle.png   # 좌표 격자와 인식 영역 표시
```

`grid.png`에서 숫자만 들어가는 영역(`%` 제외)을 찾아 설정에 `[x, y, 너비, 높이]`로 적습니다.

```json
"ocr": { "party_np": [[300, 1330, 90, 40], [940, 1330, 90, 40], [1570, 1330, 90, 40]] }
```

위 숫자는 형식 예시이며 실제 위치가 아닙니다. 항목별 영역 수는 `party_hp` 3, `party_np` 3, `enemy_hp` 3, `crit` 5, `stars` 1입니다.
이어서 화면에 보이는 값을 가르칩니다. 0~9가 모두 나올 때까지 반복하세요.

```powershell
.\.venv\Scripts\python.exe -m harness teach party_np 85 --index 0 --screenshot battle.png
```

## 선택지 스킬

스킬을 누른 뒤 선택 창이 뜨는 서번트는 기본값이 들어 있습니다. 선택지는 왼쪽부터 0, 1, 2번입니다.

| 서번트 | 스킬 | 종류 | 기본값 |
|---|---|---|---|
| Emiya, BB Dubai | S3 | `np2` | 0 (에미야는 Arts) |
| Space Ishtar | S2 | `np3` (Quick, Arts, Buster) | 1 (Arts) |
| Kukulcan | S1~S3 | `choice2` | 0 (스타 소비 안 함) |
| UDK-Barghest | S3 | `choice2` | 0 (전체 보구 유지) |
| Van Gogh (Miner) S1, Sizuki Soujyuro S3 | | `choice3` (Quick, Arts, Buster) | 1 (Arts) |
| Kishinami Hakuno, Charlotte Corday | S3 | `choice3` | 0 |
| Mélusine, Ptolemaîos | S3 | `transform` | 선택지 없음. 변신 후 카드 얼굴을 다시 저장 |

바꾸려면 설정에 적습니다. 이름은 `party`에 쓴 그대로 적고, 목록에 없는 서번트는 종류도 함께 적습니다.

```json
"choice_skills": { "Emiya": { "s3": 1 }, "Some Servant": { "s1": { "kind": "choice3", "option": 2 } } }
```

- 창이 뜨지 않으면(강화 전 에미야 등) 그대로 진행합니다. 스타가 모자라 버튼이 비활성이면 첫 번째 버튼을 누릅니다.
- 설정에 없는 버튼형 창은 첫 번째 버튼을 누릅니다. 설정에 없는 카드형 창은 X로 닫고 그 전투에서 다시 쓰지 않습니다.
- 서버는 어떤 선택지를 골랐는지 모르므로 보구 색 변화 등은 계획에 반영되지 않습니다.

## 알려진 한계

- MuMu(1920x1080, 한국 서버)의 전투 화면 인식은 확인했지만, `run --execute`로 전투를 끝까지 진행해 보지는 않았습니다.
  먼저 `plan --save-frames`로 인식 결과를 확인하세요.
- `farm`은 실제 게임에서 종화 퀘스트로 몇 판 확인했습니다. AP 회복 화면의 인식은 FGA의 실제 스크린샷으로만 확인했고, 친구 신청과 사과 사용 확인 창은
  실제 자료가 없습니다. 처음에는 `--runs 1 --save-frames`로 지켜보세요.
- `story`는 **앱에서** 실제 게임으로 후유키 8절부터 1장 4절까지 스스로 이어 가는 것을 확인했습니다(1920x1080). **PC 하네스로는** 후유키 8절 하나로 퀘스트 알아보기,
  프렌드 고르기, 파티 넣기, 출격, 첫 전투 화면까지만 확인했고, 이긴 뒤 다음 퀘스트로 이어 가는 것은 같은 규칙이지만 실제로 보지 못했습니다.
- 파티 확인 화면의 스킬·보구·어펜드 레벨과 `SUPPORT` 표시는 한국 서버 1920x1080 실제 화면으로 확인했습니다. 잠긴 스킬(`-`)은 1로 읽고, 파티 중간의
  빈 자리는 건너뜁니다. 18:9보다 넓은 화면에서의 위치는 추정입니다.
  `--save-frames`를 켜면 `nav_XXX_party.png`, `nav_XXX_party2.png`에 두 화면이 저장되니 로그에 나온 값과 비교해 보세요.
- `menu`, `formation`, 강화, 친구 포인트 소환은 **실제 기기에서 눌러 보지 않았습니다.** 메뉴 버튼, 파티 화면, 서번트 강화, 친구 포인트 소환의 위치는
  실제 스크린샷(한국 서버 16:9, 일부는 영문 서버 넓은 화면)에서 쟀습니다. 18:9보다 넓은 화면의 파티 화면과 메뉴 아이콘은 추정입니다.
- 적 게이지와 선택 창은 FGA의 실제 스크린샷으로 맞췄습니다. 다만 브레이크가 2개 이상 남은 화면과 차지가 가득 찬 화면은
  실제 자료가 없어 합성 화면으로만 시험했습니다.
- 웨이브당 적 3명까지, 마술예장은 서버가 아는 `chaldea`, `combat_uniform`만 지원합니다.
