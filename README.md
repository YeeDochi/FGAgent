<p align="center">
  <img src="docs/images/laplace_banner.png" alt="사상기록전뇌마 · LAPLACE" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.13" />
  <img src="https://img.shields.io/badge/Android-On--Device%20ONNX-3DDC84?style=flat-square&logo=android&logoColor=white" alt="Android On-Device ONNX" />
  <img src="https://img.shields.io/badge/Server-FGO%20KR-1E293B?style=flat-square" alt="FGO KR" />
  <img src="https://img.shields.io/badge/License-MIT%20(FGA%20Base)-E8C670?style=flat-square" alt="MIT License" />
</p>

<h3 align="center">새 계정에서 메인 스토리를 0부터 혼자 미는 온디바이스 FGO 자율 AI 에이전트</h3>

<p align="center">
  FGO(Fate/Grand Order) 전투를 시뮬레이션하고, 강화학습·지도학습 모델이 실제 게임 화면을 보며<br/>
  <strong>전투 · 파티 편성 · 프렌드 선택 · 서번트 육성 · 파밍 · 미션</strong>까지 스스로 수행합니다.<br/>
  PC와 인터넷 없이 스마트폰에서 혼자 실행되는 <strong>안드로이드 앱(Laplace)</strong>입니다.<br/>
  <sub>(인터넷은 새 게임 데이터 업데이트를 확인하고 받을 때만 사용합니다 · 한국 서버 전용)</sub>
</p>

---

## 빠른 안내

| 목적 | 바로가기 |
|---|---|
| **요구사항 (기준 문서)** | [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md) |
| 프로젝트 목표 · 4대 모듈 명명 · 개발 기록 | [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md) |
| 현재 상태 및 인수인계 요약 | [`HANDOFF.md`](HANDOFF.md) |
| 우선순위 작업 목록 (TODO) | [`TODO.md`](TODO.md) |
| 최근 패치노트 (UI · 신규 모드) | [`docs/PATCH_NOTES.md`](docs/PATCH_NOTES.md) |
| 전투 · 편성 · 육성 모델 개발 가이드 | [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md) |
| 게임 업데이트 시 데이터 갱신 · 재학습 | [`docs/GAME_UPDATE.md`](docs/GAME_UPDATE.md) |
| 앱 데이터 만들기와 앱 검사 | [`harness/README.md`](harness/README.md) |

---

## Laplace 앱 주요 기능

| 모드 | 설명 |
|---|---|
| **메인 스토리 자동 돌파** | 퀘스트 인식 → 서포트 스캔 → 시바 프렌드+파티 자동 편성(파티 15) → 라플라스 전투 → 패배 시 트리스메기스투스가 종화·재림·스킬·요일퀘·소환을 거쳐 자동 재도전 |
| **돌 캐기 (프리 퀘스트)** | 열린 챕터를 돌며 첫 클리어 보상이 남은 프리 퀘스트를 시바 편성 + 라플라스 전투로 자동 클리어 (지정 사과 수만 사용, 성정석 AP 회복 영구 차단) |
| **자동 강화** | 트리스메기스투스가 키울 서번트를 고르고, 모자란 종화·QP·재료를 드롭률이 가장 좋은 요일 퀘스트·프리 퀘스트에서 파밍해 레벨업·영기재림·스킬 강화를 반복. 더 할 것이 없으면 돌 캐기로 이어짐 |
| **일일 · 주간 미션** | 종화·스톤·피스·QP 요일 퀘스트 주회 + 화면 OCR로 주간 미션을 직접 판독해 최적 퀘스트 자동 진행 + 마스터 미션 보상 일괄 수령 |
| **막간의 이야기 · 강화 퀘스트** | 칼데아 게이트에 열린 막간·강화퀘를 차례로 클리어 (특정 서번트 강제 편성 퀘스트는 게임의 자동 편성 사용) |
| **강화 화면 직접 시작** | 서번트 레벨업·영기재림·스킬 강화(최대 Lv.9, 전승결정 미사용)·개념예장 강화 화면에서 바로 자동 강화 |
| **게임 데이터 OTA 업데이트** | 새 서번트·특이점·퀘스트·모델이 나오면 APK 재설치 없이 앱 내 알림 → `받기` 버튼으로 데이터 묶음(~23 MB)만 갱신 |
| **라플라스 UI & 다이얼 메뉴** | 회전형 다이얼 오버레이 메뉴, 실시간 상태 표시줄, 지구본·소환진 애니메이션(`애니메이션 연출` 토글 지원), 화면비 독립적 버튼 인식 |

### 앱 화면

<table>
  <tr>
    <th>내 계정</th>
    <th>보유 서번트</th>
    <th>모의전</th>
    <th>설정</th>
    <th>어두운 화면</th>
  </tr>
  <tr>
    <td><img src="docs/images/app-account.webp" alt="내 계정 탭: 계정을 읽은 시각, 재료와 QP" width="170"></td>
    <td><img src="docs/images/app-servants.webp" alt="보유 서번트를 레벨순으로 본 목록" width="170"></td>
    <td><img src="docs/images/app-mock-battle.webp" alt="모의전 탭: 시바가 추천한 파티와 예상 승률" width="170"></td>
    <td><img src="docs/images/app-settings.webp" alt="설정 탭: AI 모델, 게임 데이터, 추천 파티 자리" width="170"></td>
    <td><img src="docs/images/app-account-dark.webp" alt="어두운 화면으로 본 내 계정 탭" width="170"></td>
  </tr>
</table>

게임 위에 뜬 버튼을 누르면 다이얼 메뉴가 열립니다. 할 일을 고르고 `시작`을 누르면 AI가 이어서 진행합니다.

<table>
  <tr>
    <th>스토리</th>
    <th>일일·주간</th>
  </tr>
  <tr>
    <td><img src="docs/images/menu-story.webp" alt="게임 위 메뉴에서 스토리를 고른 화면" width="425"></td>
    <td><img src="docs/images/menu-daily.webp" alt="게임 위 메뉴에서 일일·주간을 고른 화면" width="425"></td>
  </tr>
</table>

---

## 시스템 구성 (4대 모듈)

```mermaid
flowchart LR
    AA["Atlas Academy DB<br/>(서번트 · 예장 · 스토리 · 사이드 퀘스트)"] -->|game_data update| DB["로컬 게임 DB<br/>(decks · ai · account)"]
    Screen["실제 게임 화면"] <-->|화면 인식 & 터치| Harness["하네스<br/>(Laplace 앱)"]
    DB --> Sheba
    DB --> Laplace
    DB --> Tris
    Harness <-->|"파티 · 프렌드 선택"| Sheba["시바 (SHEBA)<br/>445d ONNX"]
    Harness <-->|"매 턴 스킬 · 보구 · 카드"| Laplace["라플라스 (LAPLACE)<br/>1,611d Attention ONNX"]
    Harness <-->|"패배 시 육성 · 파밍 판단"| Tris["트리스메기스투스 (TRISMEGISTUS)<br/>242d RL ONNX"]
    Tris -.->|"What-If 승률 질의"| Sheba
    Chaldeas["칼데아스 (CHALDEAS)<br/>Python+NumPy FGO 시뮬레이터"] -.->|"강화학습 · GRPO · 증류"| Laplace
    Chaldeas -.->|"모의 전투 데이터"| Sheba
    Chaldeas -.->|"CampaignEnv RL"| Tris
```

| 모듈 | 역할 | 핵심 파일 / 현역 모델 |
|---|---|---|
| **칼데아스 (CHALDEAS)** | FGO 전투 규칙·서번트 효과·메인 스토리 1,332전투 + 사이드 퀘스트 1,020전투를 순수 Python+NumPy로 재현하는 시뮬레이터 | `simulator/`, `data/` |
| **라플라스 (LAPLACE)** | 매 턴 스킬·보구·커맨드 카드 선택을 결정하는 전투 모델 *(단독 실행 안드로이드 앱 이름)* | `models/fgo_sim_token_v1_best.onnx` (1,611d Attention → 56a), `laplace/train_grpo.py`, `laplace/speed_boss_distill.py`, `laplace/lookahead.py` |
| **시바 (SHEBA)** | 보유 계정으로 전투별 최적 파티(프렌드 자리 포함)와 프렌드 서포트를 평가·추천하는 편성 모델 | `models/deck_net.onnx` (445d → `[win, score]`), `sheba/deck_builder.py`, `sheba/deck_net.py`, `sheba/sheba_token.py` |
| **트리스메기스투스 (TRISMEGISTUS)** | 현재 계정과 목표 전투를 보고 출전(`FIGHT`)·레벨업·재림·스킬업·파밍을 결정하는 육성 모델 | `models/trismegistus_mlp_v2.onnx` (242d → 42a), `trismegistus/trismegistus_v2.py`, `trismegistus/train_v2.py`, `trismegistus/orchestrator.py` |
| **하네스 (앱)** | 화면 인식·조작, 계정 스캔, 스토리·프리퀘·일일/주간·막간 자동 진행 및 파티 자동 편성 | `android/` (Laplace 단독 앱) |

---

## 현재 모델 및 성능 (2026-12-27)

| 모듈 | 현재 배포 모델 / 수치 |
|---|---|
| **칼데아스 (시뮬레이터)** | NA 서번트 효과 **99.19%** (424명, 판타즈문 포함), JP **97.93%** (479명), 메인 스토리 **1,332전투** + 사이드 퀘스트 **1,020전투** DB |
| **라플라스 (전투, 기본)** | `models/fgo_sim_token_v1_best.onnx` (1,611d Attention, 56행동) — 12종 스토리 보스 **33/60 (55.0%)**, 안드로이드 온디바이스 패리티 **12/12 (100%)** *(차기 승격 대기: GRPO R2 `laplace_token_grpo_r2_best.onnx` — 초반 뉴비 **90.0%** (+17.5%p), 파밍 **4.72턴**, 일반 3웨이브 **8.28턴**, 12보스 **34/60** 역행 0건)* |
| **라플라스 (경량 338d)** | `models/fgo_sim_ppo_v9_best.onnx` (338d MLP, 654 KB, CPU < 0.1 ms) — 미학습 서번트 50판 승률 **100%** |
| **시바 (편성·프렌드)** | `models/deck_net.onnx` (`sheba_mlp_v5`, 445d MLP, 1.4 MB) — 처음 보는 계정 1,000개(학습에서 뺀 스토리 전투)에서 고른 파티의 실제 승률 **85.1%** (이전 v4 83.2%), 2부 **72.7%** (69.7%), 승률 MSE **0.031** (0.046) |
| **트리스메기스투스 (육성)** | `models/trismegistus_mlp_v2.onnx` (242d → 42a, `CampaignEnv` RL, 224 KB) — 캠페인 120회 클리어율 **56%** (v1 18%), PC-앱 52개 계정 패리티 **100%** |

> 측정 방법과 모델별 상세 비교는 [`docs/MODEL_DEV_GUIDE.md`](docs/MODEL_DEV_GUIDE.md)와 [`docs/GOAL_AND_REQUIREMENTS.md`](docs/GOAL_AND_REQUIREMENTS.md)에 있습니다. 99.19%는 Atlas Academy 효과를 시뮬레이터로 불러온 비율이며, 실제 게임과 수치를 대조한 비율은 아닙니다.

---

## 설치 및 빠른 시작

Windows PowerShell 기준이며 Python 3.13에서 확인했습니다.

```powershell
git clone https://github.com/YeeDochi/Laplace.git
cd Laplace
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

### 전투 모델 평가 (게임 없이 가능)

```powershell
# 미학습 서번트 평가 및 리플레이 생성
.\.venv\Scripts\python.exe -m laplace.eval --pool atlas_na_unseen --episodes 50 --seed-start 100 --model models/fgo_sim_token_v1_best.zip
start ppo_replay.html

# 12종 스토리 보스 평가
.\.venv\Scripts\python.exe -m laplace.quest_eval --quest all_story --model models/fgo_sim_token_v1_best.zip
```

### 실제 게임에서 쓰기 (안드로이드 앱)

게임은 앱이 합니다. PC에서 게임을 조작하는 프로그램은 없습니다. JDK 21과 안드로이드 SDK가 있으면 앱을 직접 빌드할 수 있습니다.

```powershell
cd android
.\gradlew.bat :laplace:assembleDebug    # 결과: laplace/build/outputs/apk/debug/
```

앱을 폰이나 에뮬레이터에 설치하고 게임 위에 뜬 버튼에서 시작합니다.

### 통합 대시보드 & 원클릭 실행

```powershell
.\.venv\Scripts\python.exe -m server.dashboard    # http://127.0.0.1:8768
```

Windows는 `launch_fgagent.bat`, macOS는 `launch_fgagent.command`로 브리지와 대시보드를 한 번에 켤 수 있습니다.

| 포트 | 프로그램 |
|---|---|
| `8765` | `server/bridge_server.py` (모델 HTTP 브리지) |
| `8766` | `server/web_advisor.py` (전투 조언, 기록 보기, 덱 편성) |
| `8768` | `server/dashboard.py` (통합 대시보드) |

### 모델 학습 (로컬 & Google Colab GPU)

- **Google Colab GPU 학습:** [`colab_train.ipynb`](colab_train.ipynb)에서 Google Drive(`MyDrive/FGAgent_models/`) 자동 백업과 함께 라플라스·시바·트리스메기스투스를 클라우드 GPU로 학습할 수 있습니다.
- **라플라스 GRPO (결과 기반 강화학습):**
  ```powershell
  .\.venv\Scripts\python.exe -m laplace.train_grpo --rounds 60 --battles-per-round 12 --group-size 8 --device cuda
  ```
- **시바 / 트리스메기스투스:**
  ```powershell
  .\.venv\Scripts\python.exe -m sheba.deck_builder --roster my_roster.json --quest camelot_gawain
  .\.venv\Scripts\python.exe -m trismegistus.orchestrator --sample-roster --quest camelot_gawain
  .\.venv\Scripts\python.exe -m trismegistus.train_v2 --ppo-steps 250000
  ```

---

## 폴더 구성

```text
FGAgent/
├── laplace/              라플라스 — 전투 모델 (Attention 정책, GRPO, 증류, Lookahead, ONNX)
├── sheba/                시바 — 편성·프렌드 모델 (DeckBuilder, DeckNet, GroupAttn, Token v3)
├── trismegistus/         트리스메기스투스 — 육성 RL 모델 (CampaignEnv, v2, 오케스트레이터)
├── simulator/            칼데아스 — 순수 Python+NumPy FGO 전투 엔진, 공식, 퀘스트 파서
├── env/                  강화학습 환경 (fgo_sim_env.py: 338d / 1,611d 관측, 56행동)
├── harness/              앱의 데이터 만들기(game_data.py), 앱 검사(checks/), 앱과 비교할 정답
├── android/              Laplace 안드로이드 단독 앱 (FGA 기반, 온디바이스 ONNX 추론)
├── server/               브리지 서버, 웹 조언기, 통합 대시보드
├── scripts/              Atlas Academy DB 수집 및 안드로이드 테이블 내보내기
├── data/                 서번트·예장·메인 스토리 전투 DB
├── models/               현역 배포 모델 (.zip, .pt, .onnx), 이전 버전은 models/archive/
├── tests/                단위·패리티 테스트 (2026-12-30: 1,970 passed. PC 하네스를 지우면서 그 시험도 지워 3,000여 개에서 줄어듦)
└── docs/                 목표·요구사항, 모델 개발 가이드, 패치노트, 게임 업데이트 절차
```

---

## 안전 규칙

- **영구 차단:** 상점 구매, 서번트·예장 매각, 성배·전승결정 사용, 전투 패배 시 성정석·영주 컨티뉴는 하네스와 앱 모두에서 영구 차단됩니다. 영맥석 컨티뉴는 스토리에서 사용자가 정한 개수까지만 합니다(기본 0개).
- **성정석 보호:** AP 회복이나 부활에는 어떤 설정으로도 성정석을 쓰지 않습니다. **유일한 예외는 소환**이며, 사용자가 설정에서 직접 켰을 때만 동작합니다(기본 꺼짐).

---

## 라이선스 및 출처

- **`android/` (Laplace 안드로이드 앱):** [Fate/Grand Automata (FGA)](https://github.com/Fate-Grand-Automata/FGA)를 기반으로 제작되었습니다. 원저작자 저작권 표시 및 MIT 라이선스 전문은 [`android/LICENSE`](android/LICENSE)에 포함되어 있습니다.
- **게임 데이터 (`data/`):** [Atlas Academy](https://atlasacademy.io/) 공개 API 데이터를 사용합니다.
