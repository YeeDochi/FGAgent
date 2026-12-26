# FGO 전투 시뮬레이터 사용 설명서

FGO 전투를 파이썬으로 재현하고, 그 과정을 웹 화면으로 다시 보는 도구입니다. NumPy만 있으면 돌아갑니다.

모든 명령은 `simulator` 폴더 안이 아니라 **`D:\dev\FGAgent`** 에서 실행합니다.

## 1. 전투 한 판 돌리고 보기

```powershell
.venv\Scripts\python -m simulator
```

```powershell
start simulator\replay.html
```

첫 명령이 예제 전투를 돌리고 `simulator/replay.html`을 새로 만듭니다. 이 파일은 실행할 때마다 덮어씁니다.
뒤에 숫자를 붙이면(`-m simulator 7`) 카드 배분과 난수가 다른 전투가 됩니다. 숫자가 같으면 결과도 항상 같습니다.

서번트마다 보구 레벨을 정할 수 있습니다. 적지 않은 서번트는 1레벨입니다.

```powershell
.venv\Scripts\python -m simulator 0 --np artoria=5 mash=2
```

예제 파티는 `artoria`, `zhuge_liang`, `cu_chulainn`, `altria_caster`, `heracles`, `mash`입니다. 파티를 바꾸려면 [`__main__.py`](__main__.py)의 `PARTY`를, 적을 바꾸려면 `eng.reset(...)` 부분을 고치면 됩니다.

## 2. 리플레이 화면 보는 법

- **맨 위 턴 막대:** 턴을 누르면 바로 이동합니다. 파란 막대는 준 피해, 붉은 막대는 받은 피해입니다. 작은 값도 보이도록 높이를 제곱근으로 줄였으니 정확한 값은 오른쪽 기록에서 보세요.
- **가운데:** 지금 행동의 설명과 적·아군 상태입니다. 금색 테두리는 행동한 쪽, 붉은 테두리는 맞은 쪽입니다. HP 막대의 연한 붉은 부분은 방금 잃은 양입니다.
- **NP:** `x2 50%`는 두 번 가득 차고 다음 막대가 50% 찼다는 뜻입니다.
- **아래 카드:** 윗줄이 보구, 아랫줄이 일반 카드 5장입니다. 숫자는 사용 순서입니다. 회색 카드는 고르지 않은 카드입니다.
- **오른쪽 기록:** 줄을 누르면 그 장면으로 갑니다. 화면이 좁으면 카드 아래에 나옵니다.
- **버프:** 같은 종류는 합쳐서 보여 줍니다. 마우스를 올리면 하나씩 나옵니다.

| 키 | 동작 |
|---|---|
| ← → | 이전 / 다음 장면 |
| ↑ ↓ | 이전 / 다음 턴 |

## 3. 코드로 전투하기

```python
from simulator import BattleEngine, Enemy, MYSTIC_CODES, SERVANT_POOL

party = [SERVANT_POOL[k] for k in ("artoria", "zhuge_liang", "cu_chulainn", "altria_caster")]  # 앞 3명이 전열
waves = [
    [Enemy(name="랜서", class_name="lancer", max_hp=20000, atk=3000)],
    [Enemy(name="보스", class_name="saber", max_hp=150000, atk=8000, charge_max=3)],
]
eng = BattleEngine()
eng.reset(party, waves, seed=0, mystic_code=MYSTIC_CODES["combat_uniform"])

while eng.state == "ongoing":
    for skill in eng.get_valid_actions()["skills"]:
        if skill in eng.get_valid_actions()["skills"]:  # 앞에서 쓴 스킬은 목록에서 빠짐
            eng.use_skill(*skill)
    result = eng.execute_cards(eng.get_valid_cards()[:3])  # 카드 3장을 내면 적 턴까지 진행
    print(result.turn, result.total_damage, result.state)
```

| 하고 싶은 것 | 호출 |
|---|---|
| 지금 할 수 있는 행동 모두 보기 | `eng.get_valid_actions()` |
| 스킬 사용 | `eng.use_skill(서번트 자리, 스킬 번호, 대상 아군)` |
| 보구를 바꾸는 스킬 | `eng.get_np_choices(자리, 스킬)`로 후보를 보고 `eng.use_skill(..., np_choice=번호)`로 선택 |
| 마스터 스킬 사용 | `eng.use_master_skill(스킬 번호, 대상 아군)` |
| 오더 체인지 | `eng.order_change(전열 자리, 후열 자리)` |
| 공격할 적 지정 | `eng.set_target(적 자리)` |
| 카드 3장 내기 (보구 포함) | `eng.execute_cards([...])` |
| 현재 상태를 사전(dict)으로 받기 | `eng.get_state_snapshot()` |

번호는 모두 0부터 셉니다. 쓸 수 없는 행동을 하면 `ValueError`가 납니다. 대상 아군은 필요한 스킬에만 넣습니다.

**천지인과 특공:** 적을 만들 때 속성과 특성을 넣으면 상성과 특공이 적용됩니다. 넣지 않으면 항상 1.0배입니다.

```python
from simulator import Enemy

dragon = Enemy(name="용", class_name="lancer", attribute="earth", traits=frozenset({"dragon"}), max_hp=100000, atk=5000)
```

속성은 `sky`(천), `earth`(지), `human`(인), `star`(성), `beast`(수)입니다. 특성 이름은 `data/traits.json`에 있습니다(`divine` 신성, `undead` 사령 등). 서번트와 실제 퀘스트의 적은 자동으로 들어갑니다. "남성 아군만" 같은 스킬도 이 특성을 보고 대상을 고릅니다.

**필드:** 전장의 특성을 `field_traits`로 넣으면 "햇빛이 있는 필드에서만" 같은 효과가 작동합니다. 넣지 않으면 꺼진 채로 시작하고, 필드를 바꾸는 스킬과 보구는 그대로 작동합니다. 지금 상태는 `eng.field_traits`에 있습니다.

```python
from simulator import BattleEngine, Enemy, SERVANT_POOL

eng = BattleEngine()
eng.reset([SERVANT_POOL["artoria"]], [[Enemy(name="적", class_name="lancer", max_hp=30000, atk=2000)]], seed=0,
          field_traits=("fieldSunlight", "fieldCity"))
```

이름: `fieldSunlight`(햇빛), `fieldShore`(물가), `fieldForest`(숲), `fieldBurning`(불타는 필드), `fieldCity`(도시), `fieldDarkness`(어둠), `fieldAir`(공중), `fieldImaginarySpace`(허수공간), `milleniumCastle`(천년성).

**즉사:** 직접 만든 적은 즉사하지 않습니다. 즉사가 통하게 하려면 `death_rate`를 넣으세요(1.0이면 즉사율 100%, 실제 게임의 잡몹은 대체로 0.8~1.0).

준비된 서번트: `artoria`, `emiya`, `cu_chulainn`, `zhuge_liang`, `altria_caster`, `heracles`, `mash`, `ushiwakamaru`, `jeanne_alter`.

**보구 레벨:** `SERVANT_POOL`은 보구 1레벨입니다. 다른 레벨은 `load_preset("artoria", np_level=5)`로 만듭니다. NP는 1레벨이면 100%, 2~4레벨이면 200%, 5레벨이면 300%까지 모이고, 200%부터는 오버차지 단계가 올라갑니다.

마술예장: `chaldea`, `combat_uniform`(오더 체인지 포함), `mages_association`(커맨드 셔플 포함).

## 4. 내가 만든 전투를 화면으로 보기

`BattleEngine` 대신 `RecordingEngine`을 쓰고 마지막에 저장합니다.

```python
from simulator import Enemy, SERVANT_POOL
from simulator.replay import RecordingEngine, write_html

eng = RecordingEngine()
eng.reset([SERVANT_POOL["emiya"], SERVANT_POOL["mash"]],
          [[Enemy(name="연습용 적", class_name="saber", max_hp=50000, atk=2000)]], seed=1)
while eng.state == "ongoing":
    eng.execute_cards(eng.get_valid_cards()[:3])
write_html(eng.frames, "my_battle.html")  # 실행한 폴더에 생김
```

## 5. 다른 서번트와 실제 퀘스트 불러오기

[Atlas Academy](https://api.atlasacademy.io)에서 받은 JSON 파일을 씁니다.

- **서번트 전체:** `nice_servant.json`을 받아 `load_servants("파일 경로")`를 부르면 목록이 나옵니다. 보구 레벨은 `np_level=5`처럼 지정합니다(기본 1).
- **퀘스트:** `https://api.atlasacademy.io/nice/JP/quest/{퀘스트 ID}/{단계}`를 저장해 `load_quest("파일 경로")`를 부르면 `reset`에 넣을 웨이브가 나옵니다. 필드 특성은 `load_quest_field("파일 경로")`로 읽어 `reset(..., field_traits=...)`에 넣습니다.

- **메인 스토리 전체:** `.venv\Scripts\python scripts\build_story_db.py`가 장별로 `data/story_quests/war_{장}.json.gz`를 만듭니다. 약 90 MB를 내려받습니다. `--wars 100 101`로 일부만 받을 수 있고, 이미 받은 장은 건너뜁니다. 읽을 때는 인터넷이 필요 없습니다.

```python
from simulator import story_db

for battle in story_db.find_by_korean_name("불타는 도시"):  # 이름 전체가 같은 퀘스트가 없으면 일부가 같은 퀘스트
    waves, field_traits = story_db.load_battle_waves(battle["quest_id"], battle["phase"])
```

**마신주와 비스트:** 적의 클래스로 `demonGodPillar`, `beastI`, `beastII`, `beastIII`, `beastIIIR`, `beastIIIL`, `beastIV`를 쓸 수 있습니다. 서번트 클래스로는 쓰지 않습니다.

지원하지 않는 효과는 조용히 빠집니다. 무엇이 빠졌는지는 `load_quest(경로, skipped=목록)`이나 `parse_servant(데이터, skipped=목록)`으로 확인하세요. 새 서번트 이름은 `data/ko.json`에 추가하지 않으면 화면에 영어로 나옵니다.

## 6. 강화학습에 연결하기

기존 `env/`와 `laplace/train.py`는 아직 이 시뮬레이터를 쓰지 않습니다. 연결에 필요한 재료는 준비돼 있습니다.

```python
from simulator import BattleEngine, SERVANT_POOL, Enemy, effect_features

eng = BattleEngine(enable_logging=False)  # 학습할 때는 로그 끄기
eng.reset([SERVANT_POOL["artoria"]], [[Enemy(name="적", class_name="lancer", max_hp=30000, atk=2000)]], seed=0)
state = eng.get_state_snapshot()     # 관측값 재료
actions = eng.get_valid_actions()    # 행동 마스크 재료
skill = effect_features(eng.party[0].skills[0].effects)  # 효과를 고정 크기 행렬로
print(state["party"][0]["hp"], len(actions["cards"]), skill.shape)
```

## 7. 이상 없는지 확인하기

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\python -m simulator.benchmark 100
```

두 번째는 무작위 전투 100판으로 오류, 같은 시드의 결과 일치, 속도를 확인합니다.

## 8. 실제 게임과 다른 점

실제 게임 화면의 숫자와 대조한 적은 없습니다. 공식은 공개 자료(Chaldea 소스, Atlas Academy)를 따랐습니다.

- 없는 것: HP나 앞 효과의 성공을 보는 효과, 선택지가 있는 스킬, 적의 AI 스크립트 등. **[빠진 것 전체 목록](docs/KNOWN_GAPS.md)**에 영향을 받는 서번트 수와 함께 정리했습니다
- 추정한 것: 적의 행동 순서와 카드 종류, 적이 스킬을 쓰는 확률
- 서번트는 기본이 스킬 10레벨, 최대 레벨, 포우 없음입니다. `load_preset("artoria", skill_levels=(1, 6, 10), fou_atk=1000, fou_hp=1000, level_scale=0.8)`처럼 바꿀 수 있습니다

## 9. 폴더 구성

| 위치 | 내용 |
|---|---|
| `engine.py`, `formulas.py`, `models.py` | 전투 진행, 계산식, 자료형 |
| `servant_pool.py`, `mystic_codes.py`, `quests.py` | 서번트, 마술예장, 퀘스트 |
| `replay.py`, `features.py`, `benchmark.py` | 리플레이, 학습용 수치화, 점검 |
| `fetch_trigger_skills.py` | 발동형 효과가 부르는 스킬 표(`data/trigger_skills.json`)를 다시 만드는 도구. 전투 중에는 쓰지 않음 |
| `fetch_np_variants.py` | 보구 변경 스킬이 쓰는 보구 표(`data/np_variants.json`)를 다시 만드는 도구. 전투 중에는 쓰지 않음 |
| `audit.py` | 서번트 데이터에서 아직 읽지 못하는 효과를 분류해 세는 도구 |
| `data/` | 서번트 데이터, 특성 이름, 한글 이름, 리플레이 화면 틀 |
| `docs/` | [설계 문서](docs/DESIGN.md), [빠진 것 목록](docs/KNOWN_GAPS.md), [개선 기록](docs/ITERATION_LOG.md), 작업 프롬프트 |
| `replay.html` | 마지막으로 돌린 예제 전투 |
