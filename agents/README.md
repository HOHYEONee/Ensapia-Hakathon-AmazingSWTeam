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

## Q2 Pilot 실행

공통 지식 v1.1은 원자료의 출처와 상충 관점을 유지하면서 희귀도, 수요, 공급, 획득 경로, 마이룰의 적용 지침을 추가했다. 8종 정책은 고정 규칙이 아니라 유연한 판단 성향(soft preference)이다. primary/secondary는 참고 우선 성향이며 예외 목록은 비배타적 예시다. 명시된 필수 마이룰은 유지하되 페르소나 성향과 다른 수락·거절을 허용한다. 강제 레이블 반전, 예외 비율, 고정 가치 환산식을 적용하지 않는다. Pilot에서 성향 구분이 남는지와 경직성이 과도하지 않은지를 함께 검토한다.

JSON mode를 지원하는 OpenAI 호환 chat-completions HTTPS API의 정확한 URL 및 모델 ID를 선택한다. API 키는 `LIVLY_LLM_API_KEY` 환경변수에만 설정한다(저장소에 기록 금지).

```sh
python -m agents.run_pilot --model MODEL_ID --endpoint HTTPS_CHAT_COMPLETIONS_URL --out runs/pilot1 --limit 1
python -m agents.run_pilot --model MODEL_ID --endpoint HTTPS_CHAT_COMPLETIONS_URL --out runs/pilot20 --limit 20
```

최대 20건 정상 Pilot만 허용한다. 성공 호출마다 8개 레이블 전체를 기록한다. 실패하면 중지하며 임의 abstain으로 대체하거나 자동 재호출하지 않는다. 출력은 synthetic_labels.jsonl, run.json(모델·입력/정책 해시·사용량·실패 상태), pilot_report.json(분포·일치/불일치)이다. 기존 디렉터리를 덮어쓰지 않는다. 실제 API 접근, 비용 및 판단 품질은 별도 검증 필요. Mock 테스트는 모델 품질을 입증하지 않는다.
