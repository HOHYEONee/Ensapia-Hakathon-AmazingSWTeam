# Q2 단일 Persona 평가기

Q1에서 공식 교환 조건을 검증한 시나리오만 입력한다. 기존 Baseline의 커뮤니티 판단 관행 및 상충 의견을 `domain_knowledge.json`으로 선별했다. 공식 자격 조건/기존 엔진의 사용자 조언/검색기/few-shot/Adapter/Feature Extractor를 실행하지 않는다. 기존 실행 엔진은 제거했다. Q1 공식 조건은 contracts/eligibility.md, 요청 구조는 contracts/schemas/request_payload.json에서 공유한다.

`PersonaEvaluator`는 시나리오 1건 + 공통 도메인 지식 + 8종 Persona를 한 요청에 전달하고, 8개 독립 판단을 기존 SyntheticLabel 형식으로 반환한다. 실제 모델 연동은 호출자에게 위임한다. 단일 요청으로 호출 비용을 낮추지만 같은 모델 응답에서 판단 간 상관 및 앵커링 가능성이 있으므로 Q4에서 페르소나별 차이를 검증한다.

```python
from agents import PersonaEvaluator
from contracts.validation import read_json

# complete는 (system_prompt, input_json)을 받아 JSON 문자열 또는 dict를 반환하는 모델 호출 함수
evaluator = PersonaEvaluator(complete)
labels = evaluator.evaluate(read_json("mocks/trade_scenario.json"))
```

- 기본 계약과 카탈로그 ID 검증은 유지(공식 교환 허용 여부 재검사 아님).
- 시나리오 ID·group_id·tags, 공식 조건 필드, Baseline의 결론은 모델에 전달하지 않는다.
- 모델 오류/JSON 오류/스키마 오류는 예외로 전파. 임의 레이블 생성 및 자동 abstain 금지.
- 평가기와 자료 해시는 evaluator.versions에서 조회한다. 모델 ID, 비용, 재시도 및 실행 로그는 호출자 책임이다.
- 정상군과 공식 규칙 위반·미확인 테스트군 분리는 Q1 책임. Q2에는 정상군만 전달한다. 상대 마이룰은 별개 판단 요소다.
- Q5 학습 특징은 합성 판단 분석 이후 필요한 것만 설계한다.

실제 Q1 입력은 `scenarios/scenarios.jsonl` (정상 300건), Pilot은 `scenarios/sample_scenarios.jsonl` (20건). 명시적인 예외 track은 호출 전에 제외한다.
