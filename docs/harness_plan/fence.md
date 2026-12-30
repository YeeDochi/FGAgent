# 모든 터치를 한곳에서 막는 울타리 (7단계 첫 작업)

상태: 끝났습니다(2026-12-29). `app`이 빌드되고, 화면 자료로 하는 시험 7과 8도 통과합니다(`FenceSamplesTest`). 멀쩡한 화면을 막은 경우는 없었습니다. 사과 목록 맨 아래에서는 성정석 아이콘이 잡히지 않아 실버 사과를 누를 수 있습니다. 실제 게임 확인은 남았습니다.

만들면서 계획과 달라진 것:

- `TapFence`는 `Provider<Locations>`를 받습니다. `Locations`도 `Clicker`를 필요로 해서, 바로 받으면 고리가 생겨 앱이 빌드되지 않습니다.
- `RealClicker`에서 일시정지 확인을 뺐습니다. 화면을 본 뒤에 일시정지가 걸리면, 풀린 다음 바뀐 화면을 누를 수 있었습니다. 확인은 `FencedClicker`가 화면을 보기 전에 합니다.
- 유사도는 사용자 설정과 고정값(철수와 재시도 0.8, AP 0.7) 중 낮은 쪽입니다. 설정을 높여도 울타리가 꺼지지 않습니다.
- `Withdraw.kt`는 확인 창이 안 떴으면 OK를 누르지 않고, 버튼이 아직 앞에 있으면 닫기를 누르지 않습니다. `AutoBattle`이 다시 시도합니다.
- 철수 도중 버튼이 잠깐 안 보여도 `asked`(코드에서는 `isWithdrawing`)를 지우지 않습니다. 철수 창의 자리가 아닌 곳을 누르면 지웁니다.
- `EquipmentWalk`는 거절된 뒤 창을 닫으려고 더 누르지 않습니다.

아래는 처음 계획입니다. 위와 다르면 위가 맞습니다.
 파이썬 원본은 `harness/policy.py:111-190`(`GuardedDevice`), 시험은 `tests/test_policy.py:52-146`입니다.

경로 줄임말: `S/` = `android/scripts/src/main/java/io/github/fate_grand_automata/scripts/`, `L/` = `android/libautomata/src/main/java/io/github/lib_automata/`, `A/` = `android/app/src/main/java/io/github/fate_grand_automata/`

## 결론

- 앱이 게임에 하는 모든 터치는 `Clicker`나 `Swiper`를 지납니다. 이 둘의 연결만 바꿉니다.
- 규칙은 새 파일 `S/safety/TapFence.kt` 하나에 둡니다.
- 패배 화면에서는 철수 버튼, 그 확인 창, 통신 오류의 재시도 버튼만 누를 수 있습니다.
- AP 창에서는 성정석 줄을 누를 수 없습니다. 나머지는 지금처럼 둡니다.
- 거절하면 터치하지 않고 실행을 끝냅니다. 이유를 화면에 보여 줍니다.
- **다 막지는 못합니다.** 사용자가 컨티뉴 창이나 성정석 확인 창을 이미 열어 두었거나 그림을 못 알아보면 통과할 수 있습니다("남는 위험").

## 지금 터치가 지나는 길

| 누가 | 길 |
|---|---|
| FGA 모듈, `LiveBattleGame`, `SkillCaster` 등 | `Location.click()` → `L/StandardAutomataApi.kt` → `Clicker` |
| 메뉴 이동(`MenuWalk` 등) | `LiveMenuScreen.tap`(`S/fgagent/account/MenuScreen.kt`) → `click()` → `Clicker` |
| 메뉴와 지도 끌기 | `LiveMenuScreen.swipe`, `drag` → `Swiper` |
| `AutoGiftBox`, `StoryMenu`, `RealSupportScreen` | `Swiper`를 직접 받음 |
| 실제 터치 | `RealClicker`(`L/Clicker.kt:9`), `RealSwiper`(`L/Swiper.kt:15`) → `GestureService` |
| PC 시험용 `LivePhone.kt:101-119` (`scripts/src/test`) | `adb`로 바로 누름. **앱의 길을 지나지 않음** |

- 게임을 누르려고 `GestureService`를 부르는 곳은 `RealClicker`와 `RealSwiper`뿐입니다. 구현은 `AccessibilityGestures`와 `ShizukuGestures`이고, `A/di/script/ScriptsModule.kt:46`이 고릅니다.
- 연결은 `A/di/script/LibAutomataModule.kt:37`(`swiper`)과 `:49`(`clicker`)에 있습니다.
- `OverlayButton.around`(`A/runner/OverlayButton.kt:38`)는 그 아래에 있어서 그대로 둡니다. 여기에 울타리를 두지 않는 이유는 화면 좌표만 알고, `app`은 이 PC에서 컴파일할 수 없기 때문입니다.

## 위험한 화면을 지금 다루는 방법

| 화면 | 지금 | 빈틈 |
|---|---|---|
| 패배 (AI) | `WithdrawWalk.kt:22`. 버튼을 누른 뒤, 버튼이 창 아래에 있을 때만 OK를 누름 | 이 클래스 밖의 터치는 막지 않음 |
| 패배 (FGA) | `S/modules/Withdraw.kt:24`. 버튼, 0.5초, OK, 1초, 닫기를 차례로 누름 | 확인 창이 떴는지 보지 않음 |
| AP (AI) | `AppleWalk.kt:22`. 사과 이름을 읽은 줄만 누름 | 이 클래스 밖의 터치는 막지 않음 |
| AP (FGA) | `S/modules/Refill.kt:20`. 정해진 자리를 누름 | 줄과 확인 창을 보지 않음 |

`S/safety/SafetyRules.kt:14`는 성정석 충전을 선택지에서 뺍니다. 터치 자체는 막지 않습니다.

## 설계

### 1. `S/safety/TapFence.kt` (새 파일)

- `ForbiddenTapException(message) : IllegalStateException`
  - `ScreenLostException`을 쓰면 안 됩니다. `StoryParties`, `PartyWalk`, `SkillCaster`, `StoryComeback` 등이 그것을 잡고 계속하기 때문입니다.
  - 실행 도중 `Exception`을 잡고 터치를 계속하는 곳은 찾지 못했습니다. 실행을 끝내거나 다시 던집니다.
- `TapFence(locations, find)`의 `check(at)`: 화면을 한 번 보고, 막아야 하면 예외를 던집니다.
  - `find`는 "이 영역에 이 그림이 있나"를 묻는 함수입니다. 답은 위치와 밝기(그림 대비 비율)이고, 없으면 `null`입니다.
  - `asked`를 기억하므로 `@ScriptScope`로 하나만 만들고, 아래 둘이 함께 씁니다.
- `FencedClicker(real: RealClicker, …) : Clicker`와 `FencedSwiper(real: RealSwiper, …) : Swiper`
  - 순서: `exitManager.checkExitRequested()` → `fence.check` → 실제 터치. 일시정지가 풀린 **뒤에** 화면을 봐야 합니다. 지금 `RealSwiper`에는 이 확인이 없어서 끌기 전에도 일시정지가 걸리게 됩니다.
  - 끌기는 100(스크립트 단위)보다 짧을 때만 양 끝을 검사합니다. 게임은 짧은 끌기를 터치로 봅니다. 긴 끌기는 화면을 보지 않습니다.
  - 길이와 끝점은 **`swipeMultiplier`를 곱한 뒤의 값**으로 잽니다. `RealSwiper`가 이 설정으로 끌기를 줄이므로, 원래 값으로 재면 짧아진 끌기를 놓칩니다.
- `TapFence`는 `IFgoAutomataApi`를 받지 않습니다. 받으면 `Clicker`와 서로를 필요로 하는 고리가 생깁니다. `find`는 `ScreenshotManager`, `Transformer`, `IImageLoader`, 최소 유사도 설정(`minSimilarity`)으로 만듭니다.

### 2. 연결

- `LibAutomataModule.kt:37`은 `FencedSwiper`, `:49`는 `FencedClicker`로 바꿉니다.
- 거절 이유는 **두 곳**에 넣습니다.
  - `A/runner/ScriptManager.kt:454`의 `unexpected()`: `AiScript`, `AiAccount`, `AiParty`. 지금은 "예상하지 못한 오류"만 나옵니다.
  - `A/util/ExceptionHelpers.kt:24`의 `displayMessage()`: `AutoBattle`, 레벨, 스킬. 지금은 그 뒤에 영어 메시지가 붙습니다.
- 문구는 `values/fgagent.xml`과 `values-ko/fgagent.xml`에 넣습니다. 나머지 실행(선물함, 뽑기 등)은 지금처럼 오류 내용을 그대로 보여 줍니다.

### 3. 허락하는 것

좌표는 스크립트 단위이고, x는 화면 가운데에서 잰 값입니다. 크기는 가로×세로 전체입니다.

| 화면 | 알아보는 법 | 허락 |
|---|---|---|
| 패배 | `Images.Withdraw`가 `withdrawRegion`(`Locations.kt:109`)에 있고 밝기 0.7 이상 | 찾은 버튼 둘레 400×120만. 누르면 `asked = true` |
| 철수 확인 창 | 같은 그림이 있고 밝기 0.7 미만, `asked` | `withdrawAcceptClick` 둘레 300×100, `withdrawCloseClick` 둘레 300×120, 찾은 버튼 둘레 400×120 |
| 패배 (스토리, 영맥석 허락) | 위와 같고 `Marks.ReviveStone`("영맥")이 어둡지 않게 있음 | 찾은 글자 둘레 200×100도. 누르면 `isReviving = true` |
| 영맥석 확인 창 | `isReviving`이고 `Marks.ReviveQuestion`("영맥석 1개")이 있음 | 확인 (480, 854)와 취소 (-480, 854) 둘레 300×100. 한 번 누르면 `isReviving`을 지우고, 확인이면 개수를 셈 |
| 다른 창(컨티뉴 등) | 같은 그림이 있고 밝기 0.7 미만, `asked` 아님 | 없음 |
| 위 두 창에서 통신 오류 | 거절하기 직전에만 `Images.Retry`를 `retryRegion`(`:103`)에서 찾음 | 찾으면 `retryRegion` 가운데 둘레 300×120 |
| AP 창 | `Images.Stamina`가 `staminaScreenRegion`(`:105`)에 있음 | 성정석 줄만 금지: 아이콘 가운데에서 위아래 140, x는 -700~690 |
| 그 밖 | 철수와 AP 그림이 둘 다 없음 | 모두. `asked`를 지움 |

- **재시도 줄이 필요한 이유:** `AutoBattle`은 `ConnectionRetry`를 가장 먼저 확인하고 (370, 1150)을 누릅니다. 이 자리는 철수 창의 허락 영역 밖이라, 이 줄이 없으면 오류 창 하나로 실행이 끝납니다. 철수 OK(485, 720)와는 떨어져 있습니다.
- **확인 창에서 버튼 둘레도 허락하는 이유:** 철수가 늦으면 `AutoBattle`은 `Withdraw.withdraw()`를 처음부터 다시 부르고, 창 아래의 버튼을 또 누릅니다. 막으면 지금 되던 철수가 멈춥니다.
- 0.7은 `WithdrawWalk.MIN_IN_FRONT`와 파이썬에서 이미 쓰는 값입니다.
- 스크롤 막대(x 750)는 금지 영역 밖입니다. `AppleWalk`와 `Refill`이 누르는 자리입니다.
- AP 창에는 기억할 상태가 없습니다. 성정석 줄은 목록 맨 위에만 있고, 그때는 아이콘이 보입니다. 두 코드 모두 줄을 누르기 전에 스크롤 막대로 목록 끝을 맞춥니다.
- AP 창에는 밝기 규칙을 쓰지 않습니다. 성정석이 없으면 줄이 원래 어두울 수 있어서, 밝기로 거르면 줄을 놓칠 수 있습니다.

**파이썬과 다른 점:** 어떤 사과를 먹어도 되는지는 울타리가 보지 않습니다. `AppleWalk`와 `Refill`이 설정으로 정합니다. `AGENTS.md`의 안전 규칙에 사과 종류는 없습니다. `gap.json`은 "허락된 사과와 닫기만"이라고 적었으므로, 이 차이를 사용자에게 알립니다.

### 4. 거절하기 전에 다시 보기

- 막아야 할 때만 0.5초 간격으로 최대 4번 더 봅니다. 그래도 막아야 하면 거절합니다. 기다릴 때는 `exitManager.wait`를 씁니다. 그래야 중지 버튼이 듣습니다.
- `Withdraw.kt`는 버튼을 누르고 0.5초 뒤 OK를 누릅니다. 이때 창이 아직 다 어두워지지 않았을 수 있어서 필요합니다.

### 5. 비용

- 터치 호출 한 번에 스크린샷 1장과 그림 찾기 2번입니다. `click(times = 15)`도 한 번입니다. 긴 끌기는 0번입니다. 재시도 그림은 거절하기 직전에만 찾습니다.
- 스크린샷은 `ScreenshotManager.getScreenshot()`으로 **한 번만** 받아 두 번 자릅니다. `ImageMatcher`를 쓰면 찾을 때마다 새로 찍습니다. 받은 그림은 `ScreenshotManager`의 것이므로 닫지 않고, 자른 그림만 닫습니다.
- `useSameSnapIn` 안에서는 잡아 둔 화면을 씁니다. 여기서 `snapshot()`이나 `useSameSnapIn`을 부르면 바깥의 고정이 바뀌거나 풀리므로 부르지 않습니다.
- `useColor` 안에서 누르는 곳은 없습니다. 쓰는 곳은 `BattleHudReader`와 `ScreenshotDrops`뿐이고, 둘 다 화면만 찍습니다. 그래서 울타리는 늘 흑백으로 비교합니다.
- 찾기는 앱에서 `Pattern.findBestMatch`(OpenCV)를 씁니다. 영역은 900×167과 150×150 픽셀입니다.
- 순수 코틀린 `findFast`는 이 PC에서 철수 약 21ms, AP 약 4ms였습니다(무작위 그림, 앞선 측정값). 폰에서는 더 느릴 수 있으므로 시험과 `LivePhone`에서만 씁니다.
- 폰에서의 시간은 재지 못했습니다. 터치마다 100ms를 넘으면 그때 줄입니다. 처음부터 결과를 재사용하지는 않습니다. `Refill`이 스크롤과 줄을 따로 기다리지 않고 이어서 누르기 때문입니다.

### 6. `LivePhone`

- `tap`과 짧은 `drag`에서 같은 `TapFence.check`를 부릅니다. 좌표는 4/3을 곱합니다. `find`는 `look()`과 `findFast`로 만듭니다.
- 에이전트 도구를 만들기 전에 꼭 있어야 합니다.

## 정상 터치가 통과한다는 근거

| 터치 | 확인 |
|---|---|
| `WithdrawWalk` 버튼, OK(1324,540), 닫기(952,855) | 4/3을 곱하면 허락 영역의 가운데 근처 |
| `Withdraw.kt` 버튼, OK, 닫기 | 같은 `Locations` 값 |
| `ConnectionRetry` | 재시도 줄 |
| `AppleWalk` 골드 y 647, 실버 y 943 (맨 위 목록) | 성정석 줄은 약 211~491 (줄 간격으로 계산) |
| `AppleWalk` 실버 y 403 (맨 아래 목록) | **금지 높이 안입니다.** 이때 성정석 아이콘이 안 잡혀야만 통과. 시험 8로 확인 |
| `Refill` 골드 y 634, 실버 y 922, 브론즈 y 1140, 쿠퍼 y 980, OK y 1120, 닫기 y 1240 | 금지 영역 밖 |
| 다른 모든 화면 | 가진 화면 자료 전부에서 두 그림이 나오지 않아야 함 |

## 시험

**게임과 화면 자료 없이** (`android/scripts/src/test/…/safety/`)

1. `TapFenceTest`: 그린 화면으로 표의 여섯 줄을 확인합니다. 화면은 `ComebackWalkTest`의 `DefeatPhone`(632줄)처럼 `Kr/withdraw.png`, `Kr/retry.png`, `En/stamina.png`로 그립니다. `stamina.png`는 `En`에만 있고 모든 서버가 그것을 씁니다. 16:9와 2340×1080 둘 다 봅니다.
2. 컨티뉴 창이 먼저 떠 있으면 OK를 거절합니다. 늦게 어두워지는 창은 기다렸다가 통과합니다.
3. `FencedClicker`: 거절하면 실제 터치가 0번입니다. 허락되면 `times`가 커도 한 번만 봅니다. 일시정지 확인이 화면 보기보다 먼저입니다.
4. `FencedSwiper`: 짧은 끌기는 검사하고, 긴 끌기는 화면을 보지 않습니다. `swipeMultiplier`로 짧아진 끌기도 검사합니다.
5. `WithdrawWalk`와 `Withdraw`의 순서를 울타리를 씌운 가짜 폰으로 끝까지 돌립니다. `Withdraw`를 두 번 이어서 부르는 경우와 도중에 재시도 창이 뜨는 경우도 넣습니다.
6. `TapPathTest`: `BoundaryTest`처럼 소스를 읽습니다. `GestureService`를 쓰는 곳은 정해진 파일뿐이고, `LibAutomataModule`은 `Fenced…`를 연결해야 합니다. `app`을 컴파일하지 못해도 연결을 지킬 수 있습니다.

**화면 자료가 있는 PC에서** (없으면 건너뜀)

7. `battle-hud`, `menus`, `account`의 모든 그림에서 철수 버튼과 AP 창이 잘못 잡히지 않습니다. 진짜 AP 창 그림은 뺍니다.
8. `apples-00`~`02` 그림으로 `FreeQuestTest`의 사과 시험을 울타리를 씌워 돌립니다. 성정석 줄의 실제 위치와, `apples-01`(맨 아래)에서 아이콘이 잡히지 않는 것도 확인합니다.

**집 데스크톱에서:** `app` 빌드, Hilt 연결, 거절 문구.

## 순서

1. `TapFence`와 시험 1, 2
2. `FencedClicker`, `FencedSwiper`와 시험 3~5
3. 연결, 문구, 시험 6
4. `LivePhone`
5. 전체 시험(자료가 있으면 7, 8도), `HARNESS_PROGRESS.md` 갱신

규약(`HARNESS_MODEL_CONTRACT.md`)은 바뀌지 않습니다.

## 남는 위험

**성정석이나 영주를 쓸 수 있는 경우**

- **미리 열린 성정석 확인 창:** 사용자가 연 채로 시작하면 울타리는 OK를 막지 못합니다. `Refill`은 창을 확인하지 않으므로 특히 위험합니다.
- **사용자가 끼어든 컨티뉴 창:** 앱이 철수를 누른 뒤 사용자가 그 창을 닫고 컨티뉴 창을 열면, `asked`가 남아 있어 OK가 통과합니다. 앱 혼자서는 컨티뉴 버튼을 누를 수 없습니다.
- **못 알아보기:** 그림을 찾지 못하면 막지 않습니다. 창이 철수 버튼을 완전히 가려도 같습니다. 울타리는 두 번째 방어선이고, 각 이동의 검사는 그대로 둡니다.
- **짧은 틈:** 화면을 본 뒤 터치하기 전에 화면이 바뀔 수 있습니다. 연속 터치(`times`) 도중의 변화와, `AutoGiftBox`나 `PreferredSupportSelection`처럼 고정된 화면에서 누르는 경우도 같습니다.

- **접근성 서비스가 끊긴 순간:** `AccessibilityGestures`는 서비스가 다시 붙기를 최대 10초 기다립니다. 울타리가 화면을 본 뒤라서, 그 사이 화면이 바뀌어도 누릅니다.

**지금 되던 실행이 멈출 수 있는 경우**

- **성정석 아이콘:** 선물함, 임무, 상점에도 있을 수 있습니다. `staminaScreenRegion`에 같은 크기로 나오면 그 줄의 터치에서 실행이 끝납니다. 시험 7이 중요하고, 자료에 없는 화면은 알 수 없습니다.
- **철수 그림:** `AutoBattle`은 이 그림을 다른 화면들보다 늦게 확인하지만, 울타리는 터치마다 먼저 봅니다. 그래서 지금은 드러나지 않던 잘못 찾기가 실행을 끝낼 수 있습니다. 중국 서버 그림은 60×31로 특히 작습니다.
- **전투 중 패배:** 스킬이나 카드를 누르는 도중 패배 화면이 뜨면, 지금은 다음 확인에서 철수하지만 앞으로는 그 터치에서 실행이 끝납니다. 안전한 쪽이라 그대로 둡니다.
- **`Withdraw`의 0.5초:** 다시 보기로도 창을 못 알아보면, 지금 되던 FGA 철수가 멈춥니다.

## 실제 게임을 기다려야 하는 것

- 진짜 패배 화면, 철수 창, 컨티뉴 창(영주, 성정석)의 그림. 창 아래에서 버튼이 보이는지와 밝기, 버튼 사이 간격(400×120이 옆 버튼에 닿지 않는지)
- 컨티뉴 창의 `retryRegion` 자리에 재시도와 비슷한 글자가 없는지
- 사과와 성정석 확인 창에서 뒤의 성정석 아이콘이 보이는지. 보이면 미리 열린 창도 막을 방법을 찾을 수 있습니다.
- 성정석이 0개일 때 AP 창의 모습
- 폰에서 터치 한 번에 늘어나는 시간. 화면 공유와 Shizuku 둘 다
- 한국 서버가 아닌 곳의 패배 화면 (`withdraw.png`는 다섯 서버 모두 있음)

---
범위와 확인: 사과 종류 제한, 에이전트용 연습 모드, 다른 확인 창(매각, 성배)은 넣지 않았습니다. 시험은 돌리지 않았고 코드를 읽어 정했습니다. 화면 자료가 이 PC에 없어서 성정석 줄의 위치는 계산한 값입니다. `findFast`의 시간은 다시 재지 않았습니다.
