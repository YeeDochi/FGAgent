# FGAgent 전투 하네스

PC에서 ADB로 FGO 화면을 읽고 `/v1/decide`에 판단을 맡긴 뒤 탭하는 하네스입니다. 좌표, 템플릿, 시전 순서는
[Fate-Grand-Automata](https://github.com/Fate-Grand-Automata/FGA)(MIT, `assets/LICENSE-FGA.txt`)에서 가져왔습니다.
PC가 서버를 직접 호출하므로 `adb reverse`는 필요 없습니다.

## 시작하기

```powershell
Copy-Item harness/config.example.json harness_config.json   # 파티, 적, 게임 서버를 수정
.\.venv\Scripts\python.exe bridge_server.py                 # 별도 터미널
.\.venv\Scripts\python.exe -m harness check                 # 이름, 서버, 기기 확인
.\.venv\Scripts\python.exe -m harness plan                  # 전투 화면에서 계획만 출력, 탭 안 함
.\.venv\Scripts\python.exe -m harness run --execute         # 실제로 탭해서 전투 1회 진행
```

- 전투 **1턴 시작 화면**에서 실행하세요. 스킬 아이콘의 "사용 가능" 모습을 이때 기억합니다.
- `run`은 `--execute`가 없으면 `plan`과 같습니다. 중단은 `Ctrl+C`입니다.
- 전투 한 번만 진행합니다. 서포트 선택, AP 회복, 재출격은 하지 않습니다. 패배 화면에서는 아무것도 누르지 않고 멈춥니다.

## 기기 연결

`check`가 adb, 기기, 화면을 차례로 확인하고 문제와 해결 방법을 알려 줍니다.

- **adb**: SDK, PATH, `C:\platform-tools`, MuMu, LDPlayer, BlueStacks, Nox 설치 폴더 순으로 찾습니다. 못 찾으면 설정의
  `adb_path`에 실행 파일이나 폴더를 적으세요.
- **기기**: 연결된 기기가 없으면 에뮬레이터 포트(MuMu 16384·7555, LDPlayer/BlueStacks 5555, Nox 62001 등)에 자동으로
  연결합니다. 같은 에뮬레이터가 여러 포트로 잡혀도 한 대로 셉니다.
- **`--auto-connect`** (`check`, `plan`, `run`): 이미 연결된 기기가 있어도 에뮬레이터를 찾아 우선 사용합니다.
- 기기가 여러 대이거나 포트가 특이하면 `adb_serial`에 `"127.0.0.1:16384"`처럼 적으세요.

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
2. `Attack`으로 카드를 미리 읽고 돌아옵니다. `read_cards_first: false`로 끌 수 있습니다.
3. 스킬을 실행합니다. 오더체인지 뒤에는 화면을 다시 읽고 다시 요청합니다(턴당 최대 3회 요청).
4. `Attack` 후 `cards_only`로 카드 3장을 받아 누릅니다.

서버 오류, 타임아웃, 잘못된 응답이면 그 턴의 남은 스킬은 건너뜁니다. 카드는 보구 → 상성 → B > A > Q 순으로 고릅니다.
스턴이나 인식 실패로 5장을 다 알 수 없을 때도 카드는 이 방식으로 고릅니다.
예상한 화면이 돌아오지 않으면 임의로 누르지 않고 멈춥니다.

## 화면에서 읽는 것

| 값 | 방법 |
|---|---|
| 카드 색·주인·상성·스턴, 보구 사용 가능, 스킬 사용 가능, 웨이브 변화 | 자동 |
| 아군 HP·NP, 적 HP, 크리율, 스타 | 숫자 학습 후 사용. 그전에는 기본값 전송 |
| 적 남은 브레이크, 차지, 현재 타겟 | 자동. 가려져서 확실하지 않으면 마지막 값과 턴 수로 추정 |
| 적 클래스, 최대 HP, 브레이크별 HP | 설정의 `waves` (화면 **왼쪽 적부터** 순서대로) |
| 마스터 스킬 쿨타임 | 사용 기록으로 추정 |

`visual_gauges: false`로 적 게이지 인식을 끄면 설정과 턴 수만 사용합니다.

### 숫자 학습

FGA에는 HP/NP 인식이 없어 위치와 글꼴을 직접 알려줘야 합니다.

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
- 적 게이지와 선택 창은 FGA의 실제 스크린샷으로 맞췄습니다. 다만 브레이크가 2개 이상 남은 화면과 차지가 가득 찬 화면은
  실제 자료가 없어 합성 화면으로만 시험했습니다.
- 웨이브당 적 3명까지, 마술예장은 서버가 아는 `chaldea`, `combat_uniform`만 지원합니다.
