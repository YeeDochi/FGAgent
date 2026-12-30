# Laplace (Android)

FGO 스토리를 스스로 미는 휴대폰 앱입니다. PC 없이 휴대폰 안에서 화면을 읽고, 모델로 싸우고, 파티와 프렌드를 고릅니다. 게임을 조작하던 파이썬은 2026-12-30에 지웠고, `../harness`에는 앱 데이터를 만들고 기록을 검사하는 코드만 있습니다.

## FGA에서 가져온 것

화면 캡처, 터치, 그림 찾기, 오버레이는 [Fate/Grand Automata](https://github.com/Fate-Grand-Automata/FGA)의 코드입니다. MIT 라이선스이며 [LICENSE](LICENSE)를 지우면 안 됩니다.
2026-12-19의 `dab8df3b`에서 시작했습니다. FGA의 새 변경을 가져올 때는 이 커밋부터 비교하세요. FGA의 문서, 위키, 배포 설정은 가져오지 않았습니다.

| 폴더 | 내용 |
|---|---|
| `scripts/.../scripts/fgagent`, `hud`, `safety` | 하네스: 화면 읽기, 스토리, 파티, 계정, 안전 규칙 |
| `scripts/.../scripts/ai` | 모델에 넣을 값 계산과 ONNX 실행 |
| `laplace` | 우리 앱. 앱 ID, 서명, 버전. FGA의 앱 위에 얹혀 있음 |
| `app` | FGA의 앱(라이브러리). 아직 우리 앱 화면(`assets/laplace`)과 오버레이도 여기 있음. [옮기는 계획](../docs/FGA_ON_TOP_PLAN.md) |
| 나머지 `scripts`, `libautomata`, `prefs` | 대부분 FGA 코드 |

## 새 서번트가 나왔을 때: 초상화 다시 만들기

서번트와 예장의 초상화(`app/src/main/assets`의 `faces`, `account/pictures`, `Kr/ces`)는 git에 있으므로 처음에는 할 일이 없습니다. 새 서번트나 예장이 나오면 저장소의 맨 위 폴더에서 다시 만들어 커밋하세요.

```powershell
.\.venv\Scripts\python.exe -m harness.face_cache
.\.venv\Scripts\python.exe -m harness.port_account assets android/app/src/main/assets
.\.venv\Scripts\python.exe -m harness.port_menus faces android/app/src/main/assets/faces/faces.bin
.\.venv\Scripts\python.exe -m harness.port_menus pictures android/app/src/main/assets/Kr
```

첫 줄은 Atlas Academy에서 그림 약 4,000장을 `harness_cache/`에 받습니다.

## 빌드와 시험

JDK 21과 Android SDK가 필요합니다. 이 폴더에서 실행합니다.

```powershell
.\gradlew.bat :laplace:assembleDebug
.\gradlew.bat spotlessCheck :scripts:test :app:testCiUnitTest :prefs:testCiUnitTest :laplace:testCiUnitTest
```

- APK는 `laplace/build/outputs/apk/debug/laplace-debug.apk`에 생깁니다. Kotlin 코드를 고친 뒤에는 `spotlessApply`로 모양을 맞춥니다.
- 모델에 필요 없는 계정 값은 [`gradle.properties`](gradle.properties)의 `laplace.read.*`를 `false`로 바꾸고 빌드하면 읽지 않습니다. 한 번만 해 보려면 `.\gradlew.bat :laplace:assembleDebug "-Plaplace.read.appendSkills=false"`처럼 씁니다. 전투 중에 읽는 값은 `laplace.read.battle.*`입니다. 모델이 받는 값은 [규약](../docs/HARNESS_MODEL_CONTRACT.md)에 있습니다.
- `scripts/src/test/resources`의 `account`, `menus`, `battle-hud`는 실제 계정의 화면에서 잘라 낸 그림이라 git에 없습니다. 그림이 없는 PC에서는 그 시험을 건너뜁니다.
- 하네스, 시뮬레이터, 모델이 바뀌면 앱이 쓰는 자료를 다시 만들어야 합니다. 명령은 `../harness/README.md`의 앱 부분에 있습니다.
