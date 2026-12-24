# FGAgent — 세션 핸드오프 문서 (`HANDOFF.md`)

> **다음 세션 시작 시 이 문서(`HANDOFF.md`)를 먼저 읽고, 필요 시 `ROADMAP.md`와 `simulator/README.md`를 참고하세요.**

---

## 1. 프로젝트 개요 & 현재 상태 (2026-12-24 기준)
FGO(Fate/Grand Order)의 실제 공개 전투 공식 기반 **순수 Python + NumPy 전투 시뮬레이터(`simulator/`)**와, 그 위에서 스킬·NP·보구 체인(오버차지)·마술예장·**오더체인지(6인 파티)**를 학습하는 **강화학습(`MaskablePPO`) 파이프라인**입니다.

- **GitHub:** https://github.com/YeeDochi/FGAgent (`main` 브랜치 최신 동기화 완료)
- **Phase 1 (초경량 MVP):** 완료 (`env/fgo_env.py`, 레거시)
- **Phase 2 (실제 공식 기반 코어 시뮬레이터):** 완료 (`simulator/`, `pytest` **254개 전부 통과**)
  - 데미지/NP/오버킬/오버차지(1~5)/크리티컬 스타/클래스·천지인 상성/특공/카드 내성 감소/6인 파티/마술예장(`chaldea`, `combat_uniform` 오더체인지)/브레이크 게이지(`break_bars`, `break_effects`, Atlas `shift` 파싱)/인터랙티브 HTML 리플레이(`RecordingEngine` → `write_html`)
- **Phase 3 (범용 서번트 & 스킬 일반화 RL 에이전트):** 완료 (`env/fgo_sim_env.py`)
  - Atlas Academy NA 실제 서번트 60명(`data/atlas_servants_60.json`, 14개 전 클래스 3★~5★) 구축 → **45명 학습(`atlas_train`) / 15명 미학습 평가(`atlas_unseen`)** 분리
  - **제로샷(Zero-Shot) 일반화 검증 완료:** 학습 때 단 한 번도 못 본 서번트 15명 100판 대결에서 **랜덤 62.0%(14.10T) → MaskablePPO 97.0%(11.84T)** 달성
- **Phase 4 (심화 기믹 · 스토리 퀘스트 · ONNX · 실전 어시스턴트):** 완료
  - **브레이크 게이지:** 데미지 이월 차단, 동일 서번트 콤보 오버킬, 즉사 면역/거츠 후순위 처리, `quests.py` `shift` 자동 파싱, 리플레이 다이아몬드 UI 및 RL 환경(`custom_waves`, `break_bar_prob`, `include_break_obs`) 반영
  - **실제 스토리 퀘스트 도전:** `quest_eval.py` + `data/quest_shinjuku_moriarty.json` (신주쿠 최종전 모리어티 3게이지 + 에니그마 2게이지) PPO 평가 & `quest_replay.html` 생성
  - **경량 ONNX 변환:** `export_onnx.py` → `models/fgo_sim_ppo_best.onnx` (**653.8 KB**, PyTorch 대비 **100% 행동 일치**, CPU 평균 **0.023 ms**)
  - **실전 전투 추천 CLI:** `advisor.py` (ONNX 기반 전황 JSON/대화형 코파일럿, 스킬·오더체인지·타겟·카드 3장 순서 및 대안 Top-K 추천)

---

## 2. 핵심 파일 지도 (이것만 읽으면 전체 파악 가능)

| 파일/폴더 | 역할 |
|---|---|
| `HANDOFF.md` | 본 핸드오프 문서 (현재 상태 및 다음 작업) |
| `ROADMAP.md` | Phase 1~4 전체 개발 로드맵 |
| `simulator/README.md` | 순수 FGO 전투 시뮬레이터 사용법 및 공개 API |
| `simulator/docs/KNOWN_GAPS.md` | 시뮬레이터에 아직 미구현된 FGO 기믹 목록 (브레이크 게이지 등) |
| `env/fgo_sim_env.py` | `simulator.BattleEngine`을 감싸는 `Gymnasium` RL 환경 (`Discrete(56)` 행동 마스킹, `338차원` 관측, `pool_mode` 지원) |
| `data/atlas_servants_60.json` | Atlas Academy 실제 서번트 60명 경량 JSON (`atlas_train`: 앞 45명, `atlas_unseen`: 뒤 15명) |
| `train.py` | `sb3-contrib` `MaskablePPO` 학습 스크립트 (실시간 `tqdm` 진행률 바 + `training_curve.png` 자동 저장) |
| `eval.py` | 랜덤 vs PPO 100판 동일 시드 비교 + 전투 로그 + 인터랙티브 HTML 리플레이(`ppo_replay_unseen.html`) 생성 |
| `models/fgo_sim_ppo_best.zip` | 45명 실제 서번트 풀 35만 스텝 학습 최고 성능 체크포인트 |
| `models/fgo_sim_ppo_best.onnx` | 1MB 미만 경량 ONNX 정책 모델 (653.8 KB, CPU ~0.023ms) |
| `quest_eval.py` | 실제 Atlas Academy 퀘스트 JSON 기반 랜덤 vs PPO 평가 + 리플레이 생성 |
| `export_onnx.py` | MaskablePPO → ONNX 변환 + PyTorch 정합성/추론 속도 검증 |
| `advisor.py` | 실전 전투 상태(JSON/대화형) 기반 스킬·오첸·카드 3장 추천 CLI |
| `bridge_server.py` | FGA 하네스 연동용 로컬 HTTP JSON 브릿지 서버 (`GET /v1/health`, `POST /v1/decide`) |
| `harness/` | PC에서 ADB로 화면을 읽고 탭하는 하네스. 전투, 반복 파밍, 스토리, 자유 조작 (FGA 좌표·템플릿 이식, 사용법은 `harness/README.md`) |
| `docs/FGA_BRIDGE_API.md` | FGA ↔ FGAgent 통신 프로토콜 v1.0 공식 명세서 (Kotlin 하네스 예시 포함) |
| `data/quest_shinjuku_moriarty.json` | 신주쿠 최종전(모리어티 3게이지 + 에니그마 2게이지) 실제 퀘스트 JSON |
| `data/sample_battle_state.json` | `advisor.py --state`용 샘플 전투 상태 템플릿 |
| `logs_atlas/training_curve.png` | 45명 풀 학습 곡선 그래프 |

---

## 3. 실행 환경 & 주요 명령어 (Windows PowerShell)
- **로컬 환경:** Windows PowerShell 5.1, Python 3.14, 가상환경 `.venv` (`torch`, `stable-baselines3`, `sb3-contrib`, `gymnasium`, `numpy`, `tqdm`, `matplotlib`, `pytest` 설치 완료)
- **참고:** 현재 모델(`256×256` MLP)은 GPU 없이 로컬 CPU(`--device cpu`)로 35만 스텝 약 10~11분, 평가 100판 약 20초 소요.

```powershell
# 1. 시뮬레이터 단위/통합 테스트 (248개)
.\.venv\Scripts\python.exe -m pytest -q

# 2. 45명 실제 서번트 풀 학습 (35만 스텝)
.\.venv\Scripts\python.exe train.py --env sim --pool atlas_train --timesteps 350000 --n-envs 8 --device cpu --log-dir logs_atlas

# 3. 미학습 서번트 15명 제로샷 100판 평가 + 웹 리플레이 생성
.\.venv\Scripts\python.exe eval.py --env sim --pool atlas_unseen --episodes 100 --demo-waves 3 --replay-out ppo_replay_unseen.html
start ppo_replay_unseen.html
```

---

## 4. 다음 세션 추천 작업 (Phase 4 백로그)
1. **실제 FGO 스토리 퀘스트(`simulator.quests.load_quest`) 도전:**
   - Atlas Academy 퀘스트 JSON을 불러와 특정 보스전(또는 저레어 "수행사제" 파티)에 대해 PPO 전략 탐색 및 `ppo_replay.html` 생성
2. **시뮬레이터 남은 핵심 기믹 보강 (`simulator/docs/KNOWN_GAPS.md` 참고):**
   - 브레이크 게이지(Break Bar), 적 스킬 등 스토리 고난이도 핵심 기믹 추가
3. **모바일/경량 추론용 ONNX 변환 (`export_onnx.py`):**
   - 학습된 `MaskablePPO` 정책 신경망(`338 -> 256 -> 256 -> 56`)을 1MB 미만 ONNX 포맷으로 내보내기 (온디바이스 1ms 추론 검증)
4. **실전 전투 추천 CLI/UI:**
   - 현재 전투 상태 입력 시 최적의 스킬·오더체인지·카드 3장 조합을 추천하는 오프라인 어시스턴트

---

## 5. 주의사항 / 설계 원칙
- `simulator/`는 **순수 Python + NumPy**만 사용하며, `gymnasium` / `torch` 의존성을 절대 넣지 않는다.
- `env/fgo_env.py`와 `colab_train.ipynb`는 초기 MVP 레거시이므로, 신규 기능은 `env/fgo_sim_env.py` 기준으로 작업한다.
- 생성된 리플레이 HTML(`ppo_replay*.html`, `simulator/replay.html`)은 `.gitignore` 처리되어 있으며, `simulator/data/replay_template.html`은 필수 템플릿이므로 반드시 추적 유지한다.
