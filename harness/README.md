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
| 적 클래스, 최대 HP, 브레이크 | 설정의 `waves` |
| 적 차지, 마스터 스킬 쿨타임 | 턴과 사용 기록으로 추정 |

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

## 알려진 한계

- 실제 기기에서 아직 검증하지 않았습니다. 먼저 `inspect`로 영역이 맞는지 확인하세요.
- 선택지가 뜨는 스킬(에미야 등)과 외형이 바뀌는 서번트(멜뤼진 등)는 지원하지 않습니다.
- 웨이브당 적 3명까지, 마술예장은 서버가 아는 `chaldea`, `combat_uniform`만 지원합니다.
