# Q1 교환 시나리오 생성기

팀원 원본 [커밋 3c05a23](https://github.com/gshark1348/Ensapia-Hakathon-AmazingSWTeam/commit/3c05a238fb68e161313cd9f41402774827d38f0f)의 실제 아이템 조합과 프로필, 순서를 그대로 이관했다. 정상 300건(앞 20건 Pilot), 공식 위반 30건, 미확인 30건. 원본 균형 표본 알고리즘은 보존하고 기존 Baseline 의존성 및 중복 Schema는 제거했다. Q2에서 사용하는 계약은 contracts/schemas/trade_scenario.json 하나다.

| 파일 | 역할 |
| --- | --- |
| scenarios.jsonl | 정상 300건, Q2 입력 |
| sample_scenarios.jsonl | 정상 앞 20건, Pilot |
| edge_scenarios.jsonl | Q1 검증용 예외 60건, Q2 입력 제외 |
| scenario_generator.py | 재현 가능한 균형 생성, Q1 공식 조건 검증, 보고서 생성 |
| scenario_report.json | 이관 원본 분포와 파일 해시 |

원본 request → engine_request, history → counterparty_history, tags 객체 → key=value 문자열 배열로 변환했다. group_id는 공통 SHA-256으로 재계산했다. 방향 반전 정보와 track은 tags에 보존하되 Agent에는 전달하지 않는다. 기존 원본 데이터와 생성기 버전은 보고서에서 추적한다.

정상군에만 PersonaEvaluator를 실행한다.

```python
from agents import PersonaEvaluator
from contracts import read_jsonl

evaluator = PersonaEvaluator(complete)  # 실제 모델 호출 함수 필요
for scenario in read_jsonl("scenarios/sample_scenarios.jsonl"):
    labels = evaluator.evaluate(scenario)  # 한 요청에 8개 레코드
```

저장소 루트에서:

```sh
python -m pip install -r contracts/requirements.txt
python -m contracts trade_scenario scenarios/scenarios.jsonl
python -m unittest discover -s tests -v
python scenarios/scenario_generator.py --count 20 --out /tmp/pilot
```

생성기 v2.1.0은 동일 seed·데이터·버전에서 prefix 안정성을 유지한다. 저장된 데이터는 팀원 v2.0.0 산출물을 그대로 이관했으므로 새 버전의 재생성 결과와 반드시 바이트 단위 동일하다고 가정하지 않는다. 새로 생성할 때는 별도 출력 경로 사용을 권장한다. 규칙 분류는 Q1의 표본 균형용이며 Persona 레이블이 아니다. 정상군의 필수 마이룰 위반은 개인 선호 판단에 필요한 사례로 유지한다.
