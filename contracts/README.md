# 공통 입출력 계약 v1.1

ENSAPIA 리블리 아일랜드 AI 교환 도우미의 공통 계약. 기준 커밋: `b161087a783bc6e2a0cc62c4b917228fb2882ecb`.

데이터셋 v2의 원본 Schema를 재사용한다. 기존 Baseline 요청 Schema는 `contracts/schemas/request_payload.json`으로 이전했다. v1.1의 JSON 구조와 참조 URI `urn:livly:engine:request:v1`는 호환성을 위해 그대로 유지한다. 별도 엔진 실행 의존성은 없다.

## 1. 설치 및 검증

저장소 루트에서 Python 3.11 이상으로 실행한다.

```bash
python -m pip install -r contracts/requirements.txt
python -m unittest discover -s tests -v
python -m contracts trade_scenario mocks/scenarios.jsonl
python -m contracts trade_request mocks/trade_request.json
python -m contracts synthetic_label mocks/synthetic_labels.jsonl --scenarios mocks/scenarios.jsonl
python -m contracts trade_analysis mocks/analysis_favorable.json
python -m contracts trade_result mocks/result_completed.json
```

CLI는 유효하면 종료 코드 0, 오류가 있으면 1 및 오류 경로를 반환한다. `--scenarios`를 지정하면 레이블의 시나리오 참조 및 `(scenario_id, persona_id)` 중복을 검사한다. `personas` 명령은 8종 전체 설정(P1~P8)을 검사하며 `persona`는 단일 레코드를 검사한다.

## 2. 계약 파일

| 스키마 | 사용처 |
| --- | --- |
| `request_payload.json` | 공통 요청 내부 payload (기존 v1 호환) |
| `trade_scenario.json` | Q1 → Q2/Q4/Q5, JSONL |
| `trade_request.json` | Q6 → Q5, JSON |
| `persona.json` | Q2 → Q4/Q5, 단일 Persona 객체(전체는 배열) |
| `synthetic_label.json` | Q2/Q4 → Q5, JSONL |
| `trade_analysis.json` | Q5 → Q3/Q6, JSON |
| `trade_result.json` | Q6 → Q3, JSON |
| `manifest.json` | 재현성 메타데이터, JSON |

원본 Item은 필수 키 58개를 보존한다. 기존 엔진 응답 계약은 제거했다. 모든 `mocks/`의 프로필과 판단은 합성 예제이며 실제 수락/거절 데이터가 아니다. `persona.json`은 계약 테스트용 예제 한 종(P2)이고 실제 8종 설정은 `agents/personas.json`이다.

## 3. 공통 요청 검증

```python
from contracts import ContractValidator, engine_payload
from contracts.validation import read_json

validator = ContractValidator()
scenario = read_json('mocks/trade_scenario.json')
validator.validate('trade_scenario', scenario)
validator.validate('request_payload', engine_payload(scenario))
```

`engine_request` 키와 `engine_payload` 함수명은 기존 Q1/Q6 코드 및 JSON의 호환성을 위해 유지한다. 설명용 `explanation_mode`, 검색용 `context_query`는 호환 전용이며 Q2에서 무시된다. 엔진 API 서버는 존재하지 않는다.

- `proposal.give`는 요청자가 주는 아이템, `proposal.receive`는 요청자가 받는 아이템이다. Agent는 상대(counterparty) 관점에서 판단한다.
- ID는 실제 원본의 `category_key/5자리 숫자`를 유지한다. MVP 범위에서는 proposal, wishlist, inventory, tradeability, 금지 아이템 및 history에 등장하는 ID가 100개 카탈로그에 존재해야 한다. 실제 전체 게임 인벤토리 연동 시 이 제한은 별도 확장 필요하다.
- `null`은 미확인, `[]`는 알려진 빈 목록, `0`은 실제 0이다. 누락된 inventory ID는 0개 보유가 아니라 미확인이다.
- 데이터셋의 `tradeable`은 원본 그대로 보존한다. 가상 시나리오의 교환 가능 여부는 각 프로필의 `tradeability`에만 명시한다.
- 계약 검증은 구조·ID·날짜·마이룰 형식 등의 유효성을 검사한다. 교환 자체의 허용 여부는 Q1에서 [공식 조건](eligibility.md)에 따라 확인한다. blocked/unknown은 계약 형식상 유효할 수 있으므로 Q2 입력 정상군과 구분한다.
- `counterparty_history`는 상대 관점이며 과거 관측값을 현재 값으로 대체하지 않는다.

## 4. 그룹 해시 및 학습 누수 방지

```python
from contracts import canonical_group_id
scenario['group_id'] = canonical_group_id(scenario['engine_request']['proposal'])
```

각 방향에서 동일 ID 수량을 합산하고 `[item_id, quantity]` 리스트를 ID순으로 정렬한다. 두 방향을 사전순으로 다시 정렬한 뒤 UTF-8 JSON(ensure_ascii=False, separators=(',', ':'))의 SHA-256 소문자 64자리 해시를 계산한다. 예제 입력의 해시는 `b9d7b51286fdec2ce292d24e2bbe9310ad1880e2e2ece659658218d7292855c7`이다. 역방향·규칙/위시 변형에도 동일한 해시를 유지한다. 동일 group_id는 같은 학습/검증/테스트 분할에 배정한다. tags, reason, 정답에서 파생된 factors는 ML 입력으로 사용하지 않는다.

## 5. 분석 및 캐릭터 이벤트

`suitability_score`는 내부 0~100 정수 또는 null이며 실제 성사 확률이 아니다. 65 이상 favorable, 35 이하 unfavorable, 36~64 neutral, null unknown(저신뢰). 확인된 필수 조건 위반이면 점수 0 및 unfavorable와 위반 근거를 반환한다. 선택적 `agent_results`는 persona_id/decision/reason 또는 persona_id/probabilities(accept, reject, abstain 합계 1) 형식이다. 점수 산출 및 개인화 가중치는 Q5에서 구현한다. 유보와 API 오류를 구분한다.

`TradeResult`는 pending, accepted, completed, rejected, cancelled, expired를 구분한다. `validate_result_link(analysis, result)`는 이전 분석의 trade_id와 점수 일치를 검사한다. 실제 결과를 예측으로 생성하지 않는다.

manifest는 실제 데이터셋 SHA-256, 사용한 공통 도메인 지식의 SHA-256, 필요한 버전을 기록한다. 별도 투영 카탈로그가 없으므로 catalog_sha256은 null로 기록한다. 미사용 rules_version/corpus_sha256, 기타 stage 버전 및 seed는 null로 기록한다.

## 6. 범위 및 테스트

공통 계약은 Schema, validator, CLI, mock, 테스트를 포함한다. Q2 실행기는 agents/에 제공하며 모델 API 연결 및 Q4 대량 생성은 후속 범위이다. Q5 특징 설계와 모델 학습은 합성 판단 검증 이후 결정한다. 테스트는 실제 100개 Item과 Q2 Mock 평가를 사용하며 기존 엔진 없이 실행한다.
