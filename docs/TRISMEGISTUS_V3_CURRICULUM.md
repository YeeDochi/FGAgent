# 트리스메기스투스 v3 커리큘럼 설계 (칼데아스 직접 시뮬레이션 기반)

작성: 2026-12-31  
관련 규약: [`HARNESS_MODEL_CONTRACT.md`](HARNESS_MODEL_CONTRACT.md) (규약 버전 4 — `next`), [`CHALDEAS_TRAINING.md`](CHALDEAS_TRAINING.md)

---

## 1. 왜 방법론을 바꾸는가

1. **시바 채점자 의존 제거:** 기존 트리스메기스투스 v2는 `deck_net.onnx`(채점자 시바)의 `What-If Δwin`에 의존해 `CampaignEnv`를 돌렸다. 그러나 새 시바(`sheba_v2`)가 계정에서 파티를 직접 뽑는 **생성/드래프트 모델**로 전환되면서, 기존 채점자에 의존하는 구조를 유지하기 어려워졌다.
2. **규약 v3 행동 공간 확장:** `next`는 이제 단순 `Fight / RaiseLevel / RaiseSkill / Farm / Summon`을 넘어 `Ascend`(영기재림), `Collect(quest, times)`(프리퀘 재료 파밍), `ahead`(패배 전 미리 키우기), `Revive`(영맥석 이어하기), `GiveUp(isForbidden)`까지 포함한다.
3. **Rust 칼데아스 확보:** 새 엔진(`chaldeas/` + `laplace/battles.py`)이 초당 190판+ 속도로 실제 한국 서버 서번트·스토리 전투를 직접 굴릴 수 있으므로, **학습 단계에서는 시바 채점자 없이 칼데아스 실전 롤아웃으로 직접 승패와 AP 효율을 평가**할 수 있다.

---

## 2. 4단계 점진 커리큘럼 (Stage 0 → 3)

의존성 체인(`재료 파밍 → 재림 → 종화 파밍 → 레벨업 → 스킬업 → 출격`)이 길어 한 번에 풀 캠페인으로 RL을 돌리면 보상이 희박해 수렴하지 않는다. 아래 4단계로 행동과 자원 제약을 순차 개방한다.

| 단계 | 이름 | 열린 행동 | 초기 조건 & 시나리오 | 핵심 학습 목표 |
| :--- | :--- | :--- | :--- | :--- |
| **Stage 0** | `instant_raise` | `Fight`, `RaiseLevel`, `Ascend`, `RaiseSkill` | 스토리 전투 1개 + **종화·QP·재료 충분** | 파밍 노이즈 없이 **"누구의 레벨/재림/스킬을 올려야 이 전투가 뚫리는가"** 본능 학습 |
| **Stage 1** | `resource_bottleneck` | Stage 0 + `Farm(ember/qp)`, `Collect`, `ahead` 절반 | 전투 1개, **종화·QP·재료 중 하나가 부족** | 부족 자원을 1~3회 파밍 → 즉시 육성 → 돌파하는 **수단-목적 체인** 학습 |
| **Stage 2** | `campaign_ahead` | Stage 1 전체 + `ahead` 모드 혼합 | **실제 스토리 순서로 이어지는** 전투 3~8개, 절반은 패배 전 `ahead` | 단기 카운터 vs 장기 범용 주력 투자 균형, **미리 키우기(`ahead`)** 및 캠페인 총 AP 최소화 |
| **Stage 3** | `full_v3` | Stage 2 + `Revive`, `Summon`, `GiveUp` | 영맥석 잔량(`revival.state`), 배너(`banners`), 권한 제한(`mayRaise`/`mayUseMaterials`) | 육성 불가/고비용 기믹전에서의 영맥석 판단, 소환 가치 판단, 권한 제한 시 깔끔한 포기 |

---

## 3. 모듈 분리 (플러그인 구조)

트리스메기스투스 환경(`trismegistus/chaldeas_curriculum.py`)은 **편성기(`party_fn`)와 전투기(`battle_fn`)를 콜백으로 주입**받는다.

`Stage 3`은 아직 코드에 없다.

- **초기 PC 테스트 / Stage 0~1 탐색:** `party_fn = laplace.accounts.best_party`, `battle_fn = fast_rule_policy`
- **실전 정밀 학습 (형님 모델 연동 후):** `party_fn = sheba_v2`, `battle_fn = laplace_v4`로 교체만 하면 환경·커리큘럼 코드는 그대로 유지된다.

---

## 4. 보상 설계 (채점자 비의존, 순수 결과 + AP 효율)

- **`Fight` 승리:** `+4.0` + 속도/생존 보너스(`+0.5 * battle_score_norm`) − 전투 AP 비용(`0.001 * 그 전투의 AP`)
- **`Fight` 패배:** `-1.5` (육성 없이 `losses >= 3`이면 다른 할 일이 있는 한 `Fight`를 막는다. 누군가 키우면 `losses`는 0이 된다). 한 전투에서 5번 지면 `-3.0` 추가 페널티와 함께 종료
- **`RaiseLevel` / `Ascend` / `RaiseSkill`:** 직접 행동 페널티 없음(0), 단 앱의 `account/costs.json`과 게임의 경험치표대로 종화·QP·재료 차감. 전승결정이 드는 스킬 10은 올리지 않는다
- **`Farm` / `Collect`:** 소모 AP에 비례하는 가벼운 비용(`-0.001 * ap_spent`) → 무의미한 과파밍은 억제하되 필요한 육성 파밍은 주저하지 않도록 유도
- **캠페인 완주 (Stage 2+):** `+8.0` 보너스

---

## 5. 학습 파이프라인 (Teacher → BC → RL)

1. **Stage 0~2 Teacher 수집:** 앞으로 나올 전투에서 가장 쓸모 있을 서번트를 골라 몇 번 키우고 다시 싸우는 규칙(`best ahead`)의 행동을 모은다 → **Behavior Cloning(BC) 사전학습**.
2. **Stage 2~3 RL 파인튜닝:** BC 가중치에서 시작해 **Masked PPO**로 연속 캠페인 최적화 (로컬 RTX 5060 GPU + Rust 칼데아스 CPU 배치).
3. **비교:** 학습에 쓰지 않은 스토리 전투에서 단순한 규칙(안 키우기, 무작위, 높은 레어도부터, 지금 강한 순, 앞으로 강한 순)과 같은 계정으로 겨룬다. **이 규칙들보다 확실히 낫지 않으면 앱에 넣지 않는다.**

### 학습을 길게 돌리기 전에 알아 둘 것 (2026-12-31에 잰 값, 학습 없이 규칙만)

- **전투마다 5번까지 도전하므로 육성의 효과가 승률에 작게 나온다.** 간단한 전투 규칙(형님 저장소의 `laplace/rule.py`)으로 싸우면 안 키워도 71%를 이기고, 앞을 보고 키우는 규칙은 +3.0%p [+0.9, +5.1]다(계정 280개). 진 횟수와 AP를 함께 봐야 한다.
- **키우는 효과의 상한:** 한 번만 싸울 때 가장 강해질 6명을 끝까지 키우면 승률이 74% → 86%다(계정 150개). 무작위로 싸우면 48% → 69%다.
- **종화·QP 획득량과 먹일 때 드는 QP는 잰 값이 아니다**(`Yields`). 이 숫자가 틀리면 언제 모으러 갈지를 잘못 배운다. 앱에서 실제로 세어 바꿔야 한다.
- 전투를 무작위로 하는 기본값은 코드 확인용이다. 본 학습 전에 `battle_fn`을 라플라스 v2나 `rule.py`로 바꾼다.

---

## 6. 규약에 더한 것

모델이 보는 값 가운데 아래 둘은 규약 버전 4에서 `NextQuestion`에 더했다. 이제 앱이 넘겨준다.

- `upcoming`: 이번 전투 다음에 나올 스토리 전투들(순서대로, 자료에 있는 끝까지. 모델은 앞의 30개만 본다). 무엇을 위해 키우는지가 여기 있다.
- `defeats`: 이번 전투에서 진 횟수. `losses`와 달리 누군가 키워도 0이 되지 않는다.

`Collect`는 서번트를 가리키고, 어느 퀘스트를 몇 번 돌지는 계산으로 정한다(부족한 재료의 몫 ÷ AP). 규약대로 이기기 전후에는 가진 것만 쓰고, 진 뒤에는 요일 퀘스트를, `ahead`에서는 끝낸 장의 프리 퀘스트도 돈다.

---

## 7. PC에서 바로 실행해 보기

```powershell
# 1. Rust 칼데아스 DLL 빌드 + 게임/Atlas 데이터 준비 (최초 1회)
cd chaldeas; cargo build --release; cd ..
.\.venv\Scripts\python.exe chaldeas/tools/fetch_data.py
.\.venv\Scripts\python.exe chaldeas/tools/fetch_atlas.py chaldeas/data/atlas

# 2. 칼데아스 스토리 퀘스트 풀 생성 (최초 1회, data/chaldeas_pool)
.\.venv\Scripts\python.exe -m laplace.stages

# 3. 트리스메기스투스 v3 커리큘럼 환경 스모크 테스트 (Stage 0~2 + 칼데아스 속도 측정)
.\.venv\Scripts\python.exe -m trismegistus.chaldeas_curriculum --smoke

# 4. 학습, 끝나면 단순한 규칙과 비교
.\.venv\Scripts\python.exe -m trismegistus.train_v3_curriculum

# 5. 비교만 다시
.\.venv\Scripts\python.exe -m trismegistus.train_v3_curriculum --compare models/experiments/trismegistus_v3/trismegistus_v3.pt
```
