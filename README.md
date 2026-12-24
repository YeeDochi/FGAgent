# FGAgent

FGO(Fate/Grand Order)의 실제 공개 전투 공식 기반 **순수 Python + NumPy 전투 시뮬레이터(`simulator/`)**와, 그 위에서 스킬 타이밍·NP 수급·보구 체인(오버차지)·마술예장·**오더체인지(6인 파티)**를 스스로 학습하는 **강화학습(`MaskablePPO`) 에이전트** 프로젝트입니다.

---

## 프로젝트 구조

```text
FGAgent/
├── simulator/          # 순수 FGO 전투 시뮬레이터 (Atlas Academy JP 데이터, 6인+오첸+오버차지+리플레이)
│   ├── README.md       # 시뮬레이터 단독 사용 설명서
│   ├── engine.py       # 턴 진행, 6인 파티, 오더체인지, 마술예장, 적 AI
│   ├── formulas.py     # 실제 FGO 데미지/NP/오버킬/스타/클래스·천지인 상성 공식
│   ├── models.py       # 데이터 기반 Servant, Enemy, Skill, Effect, Buff 모델
│   ├── servant_pool.py # Atlas Academy 실제 서번트 9종 + JSON 로더
│   ├── mystic_codes.py # 마술예장 (칼데아 기본 예장, 칼데아 전투복)
│   ├── quests.py       # Atlas Academy 퀘스트 JSON 로더
│   ├── features.py     # RL용 스킬 효과 수치화
│   └── replay.py       # 인터랙티브 웹 리플레이(HTML) 생성기
├── env/
│   ├── fgo_sim_env.py  # 실제 simulator.BattleEngine을 감싸는 Gymnasium RL 환경 (기본)
│   └── fgo_env.py      # 초경량 MVP 전투 환경 (레거시/빠른 실험용)
├── tests/              # 시뮬레이터 단위/통합 테스트 (248개)
├── train.py            # MaskablePPO 학습 (실시간 tqdm 프로그레스 바 + 학습 곡선 PNG 저장)
├── eval.py             # 랜덤 vs 학습된 PPO 100판 비교 + 전투 로그 + ppo_replay.html 생성
├── models/             # 학습 완료된 모델 체크포인트 (.zip)
├── logs_sim/           # 학습 진행도 CSV 및 학습 곡선 그래프 (training_curve.png)
├── ROADMAP.md          # 단계별 개발 로드맵
└── requirements.txt    # 필요 파이썬 패키지
```

---

## 집(다른 PC)에서 바로 이어서 하는 방법 (Windows PowerShell)

### 1. 저장소 클론 및 가상환경 세팅
```powershell
git clone https://github.com/YeeDochi/FGAgent.git
cd FGAgent

python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. 시뮬레이터 정상 동작 확인 & 리플레이 보기
```powershell
# 248개 공식/전투 단위 테스트 실행
.\.venv\Scripts\python.exe -m pytest -q

# 시뮬레이터 예제 전투 1판 실행 후 웹 브라우저로 리플레이 보기
.\.venv\Scripts\python.exe -m simulator
start simulator\replay.html
```

### 3. 강화학습(`MaskablePPO`) 학습하기
실제 FGO 시뮬레이터(`--env sim`, 6인 랜덤 파티 + 칼데아 전투복 + 오더체인지)에서 학습합니다.
로컬 PC CPU만으로도 약 4~5분이면 30만 스텝 학습이 끝납니다.

```powershell
# 본 학습 (30만 스텝, 실시간 프로그레스 바 + logs_sim/training_curve.png 자동 저장)
.\.venv\Scripts\python.exe train.py --env sim --timesteps 300000 --n-envs 8 --device cpu
```

### 4. 랜덤 vs 학습된 PPO 100판 비교 & AI 전투 웹 리플레이 보기
```powershell
# 100판 동일 시드 비교 + 3웨이브 전투 로그 + ppo_replay.html 자동 생성
.\.venv\Scripts\python.exe eval.py --env sim --episodes 100 --demo-waves 3

# 학습된 AI가 직접 오첸·스킬·보구 쓰는 전투를 브라우저로 구경하기
start ppo_replay.html
```

> **참고:** 경량 MVP 환경(`env/fgo_env.py`)을 쓰고 싶을 때는 `--env mvp` 옵션을 주면 됩니다.

---

## 작업 이어갈 때 참고 문서
- 전체 프로젝트 로드맵: [`ROADMAP.md`](ROADMAP.md)
- 시뮬레이터 상세 설명서: [`simulator/README.md`](simulator/README.md)
- 시뮬레이터 개선 기록: [`simulator/docs/ITERATION_LOG.md`](simulator/docs/ITERATION_LOG.md)
