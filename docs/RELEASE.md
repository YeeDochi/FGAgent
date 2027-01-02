# 앱 릴리즈하기

앱을 GitHub 릴리즈로 내보내는 순서입니다. **올리는 것은 사용자가 말할 때만 합니다.** 게임 데이터는 따로이고 [`GAME_UPDATE.md`](GAME_UPDATE.md)에 있습니다.

| 앱 | ID | 서명 | 쓰는 곳 |
|---|---|---|---|
| 정식 (`release`) | `io.github.yeedochi.laplace` | 사용자의 키 | 모두에게 배포 |
| 시험용 (`debug`) | `io.github.fate_grand_automata.test` | `fgadebug.keystore` | 개발하면서 폰과 에뮬레이터에 설치 |
| 정식의 연습 (`ci`) | `io.github.yeedochi.laplace.debug` | `fgadebug.keystore` | 키 없이 정식과 같은 방법으로 줄인 앱을 확인 |

셋은 안드로이드에서 서로 다른 앱이라 함께 설치되고, 계정과 설정도 따로입니다. **정식 앱의 ID와 키는 첫 릴리즈 뒤에 바꿀 수 없습니다.** 바꾸면 이미 쓰는 사람은 업데이트를 받지 못합니다.

## 처음 한 번: 서명 키 만들기

사용자가 직접 합니다. 비밀번호를 두 번 묻습니다. 저장소 밖에 만듭니다.

```powershell
& (Get-ChildItem "$HOME\.jdks\*21*\bin\keytool.exe" | Select-Object -Last 1).FullName -genkeypair -v -keystore "$HOME\laplace-release.jks" -alias laplace -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=Laplace"
```

**키 파일과 비밀번호를 다른 곳에도 보관합니다.** 잃어버리면 다시 만들 수 없습니다. 깃에 올리지 않고, 채팅에도 적지 않습니다.

키는 2026-12-31에 만들었습니다. 그 인증서의 지문이 `scripts/release_app.py`의 `SIGNER`에 있어서, 다른 키로 서명한 앱은 내보내지 못합니다.

## 비밀번호 저장

`scripts\build_release.ps1`은 처음 넣은 비밀번호가 맞으면 `laplace-release.password`에 저장합니다. 키와 같은 폴더(`$HOME`)이고 저장소 밖입니다. 윈도우가 암호화하므로(DPAPI) **이 PC의 같은 윈도우 사용자만** 열 수 있습니다. 비밀번호만 미리 넣어 두려면 이렇게 합니다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1 -OnlyPassword
```

- 그 사용자로 도는 프로그램은 묻지 않고 서명할 수 있습니다. 그래도 **올리는 것은 사용자가 말할 때만** 합니다.
- **백업이 아닙니다.** 윈도우를 다시 깔면 못 엽니다. 비밀번호는 다른 곳에도 보관합니다.
- 그만두려면 그 파일을 지웁니다. 다음부터 다시 묻습니다.

## 릴리즈할 때마다

1. `android/gradle.properties`의 `laplace.version`을 올립니다. 세 자리이고, 뒤의 두 자리는 100보다 작아야 합니다.
2. `docs/releases/<버전>.md`에 받는 사람이 읽을 안내를 씁니다.
3. 전체 시험을 돌립니다: `android` 폴더에서 `.\gradlew.bat spotlessCheck :scripts:test :app:testCiUnitTest :prefs:testCiUnitTest :laplace:testCiUnitTest`. GitHub도 이 네 모듈을 돌립니다(0.1.3 때 `:laplace`를 빠뜨려 올린 뒤에 알았음). 앱 묶기와 함께 돌리면 메모리가 모자랄 수 있으니 따로 합니다.
4. 커밋하고 `main`에 머지하고 푸시합니다.
5. 정식 앱을 만듭니다. 키 비밀번호는 처음 한 번만 묻고, 사용자가 넣습니다(아래 ‘비밀번호 저장’). 자바와 안드로이드 SDK는 스스로 찾고, 못 찾으면 `JAVA_HOME`과 `ANDROID_HOME`을 정하라고 나옵니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
   ```

6. 끝나면 ID, 버전, 서명, 폰 종류를 저절로 확인합니다. 맞지 않으면 내보내면 안 된다고 나옵니다. 나중에 다시 보려면 `python scripts/release_app.py check`를 돌립니다.
7. 그 파일을 폰에 설치해 스토리 전투 하나를 봅니다.
8. **사용자가 말하면** 올립니다. 릴리즈를 먼저 만들고, 그 다음에 이미 설치된 앱들에 알립니다(`game-data` 릴리즈의 `app.json`).

   ```powershell
   .\.venv\Scripts\python.exe scripts\release_app.py publish
   ```

## 앱이 새 버전을 아는 방법

앱은 게임 데이터를 확인할 때 `app.json`도 봅니다. 거기 적힌 번호가 더 높으면 ‘내 계정’과 게임 위의 창에 알립니다. ‘보기’를 누르면 브라우저에서 그 버전의 릴리즈 화면을 엽니다. 앱이 스스로 받거나 설치하지는 않습니다.
