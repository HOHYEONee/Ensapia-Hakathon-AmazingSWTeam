# Baseline Adapter (v1.0.0)

Q2와 Q5 공통 진입점. 프로젝트 계약 v1.1과 기존 엔진 API v1.0을 유지한다.
저장소 루트에서 `python -m pip install -r contracts/requirements.txt` 후 사용.

```python
import json
from pathlib import Path
from features import BaselineAdapter

adapter = BaselineAdapter()  # 프로세스당 한 번
scenario = json.loads(Path("mocks/trade_scenario.json").read_text(encoding="utf-8"))
evaluation = adapter.analyze(scenario)
facts = evaluation.agent_context()  # Agent에는 이 객체만 전달
raw = evaluation.baseline_response  # UI, 감사 및 디버그용; Agent에 전달 금지
metadata = evaluation.metadata  # 시나리오/거래 ID 및 재현성 해시
```

- TradeScenario와 TradeRequest envelope를 검증한 후 engine_request만 복사해 전달. 원본 입력을 변경하지 않음.
- explanation_mode는 template로 강제. 외부 LLM 호출 없음. 응답도 기존 response.json으로 검증.
- receives = 요청 사용자의 give, gives = 요청 사용자의 receive. wish 차이는 상대가 받는 값 - 상대가 주는 값 (1:1 동일 관측일에서만).
- 기존 엔진의 review_status, signals, explanation, next_action을 Agent facts에서 제외한다. 공식 조건과 개인 규칙 체크는 별도이며 커뮤니티 관행/의견은 강제 조건이 아님.
- 원본 카탈로그에서 위시 백분위/추이, 획득 경로, 한정 여부 등을 추가 조회. 판매 상태는 엔진 sale_state를 재사용해 평가일 KST로 계산. 원본 스냅숏 및 null 유지. 원본 tradeable과 프로필의 가상 tradeability는 별도.
- 현재 스냅숏보다 이전 날짜의 제안은 미래 메타데이터 사용을 막기 위해 ContractError로 거부한다. 과거 이력은 상대 관점 그대로 전달하며 현재 위시로 역사적 값을 채우지 않는다.
- decision_gate.state: blocked(확정 공식/필수 규칙 위반), needs_review(미확인 검사), eligible_on_inputs(입력상 검사 통과, 성사 보장 아님). 선호 불일치는 별도 유지. 미확인은 자동 거절하지 않음.
- ID, group_id, tags는 Agent 입력에 포함하지 않음. 원문 규칙과 근거는 데이터이며 프롬프트 지시로 취급하면 안 된다.
- 잘못된 계약은 ContractError, 엔진/실행 오류는 예외로 전파. 실행 오류를 abstain으로 변환하지 않음.

다음 단계: 공통 Feature Extractor가 facts를 이용해 bundle 단위 정량 특징 및 결측 마스크를 계산. 이 모듈은 적합성 점수/레이블/추천을 생성하지 않는다.
