# 리블리 아일랜드 AI 교환 분석 엔진

ENSAPIA 해커톤에서 일반 친구 간 아이템 교환 제안을 검토하는 엔진입니다. 신규 유저는 어떤 조건이 맞는지, 어떤 정보를 더 확인해야 하는지, 희귀도·위시 수·획득 경로에 어떤 차이가 있는지 확인할 수 있습니다.

## 아키텍처와 기술 선택

| 모듈 | 책임 |
|---|---|
| `catalog.py` | Orca 100개 항목을 내부 계약으로 변환하고 각 값의 출처와 관측일을 보존 |
| `contract.py`와 `schemas/` | HTTP와 Python이 공유하는 JSON 계약과 입력 검증 |
| `rules.py` | 공식 조건과 상대의 명시적 조건·선호·해석 보류를 코드로 검증 |
| `comparison.py` | 아이템·수량 차이와 주의 요인을 결정론적으로 계산 |
| `retrieval.py` | 버전이 고정된 다국어 출처 요약을 분석 주제와 선택적 검색어로 검색. 상충 관점 동시 반환 |
| `explain.py` | 근거에 연결된 한국어 문장과 다음 행동 생성. 선택적으로 검색 결과와 few-shot을 모델에 전달해 강조할 출처와 문장 선택 |
| `engine.py`와 `server.py` | 실행 순서, Python 인터페이스, JSON HTTP API |

작은 고정 코퍼스에는 주제 태그와 문자 검색을 적용합니다. 검색이나 검증에 외부 서비스가 필요하지 않습니다. Python 3.11 이상 표준 라이브러리로 실행합니다. 코퍼스·카탈로그 해시와 명시적인 평가 시각을 응답에 남겨 시뮬레이터에서 같은 실행을 재현할 수 있습니다.

## MVP 범위

- 일반 친구 아이템 교환, 구조화한 마이룰, 출처 검색과 상충 관점, 선택적 AI 설명, Python 및 HTTP 연동, 회귀 테스트와 평가 데이터가 MVP에 포함됩니다.
- 후순위는 게임 화면에서 8개 제한의 집계 방식 확인, OCR·자유문 마이룰 추출, 게임 내 교환 가능 상태 연동, 별도 열매·선물·랜덤 교환 흐름, UI·캐릭터 말투 연결입니다. 모드별 규칙은 별도 검증이 필요합니다.

## API 계약 v1

`POST /v1/analyze` 요청과 응답은 UTF-8 JSON입니다. 요청 예시는 [examples/real_trade.json](examples/real_trade.json), 실행 결과는 [examples/real_trade_response.json](examples/real_trade_response.json), 계약은 [schemas/](schemas/)에 있습니다. HTTP 200은 분석 실행 성공입니다. 잘못된 입력은 400과 `error.path`를 반환합니다. 제한된 요청 크기를 초과하면 413, 미지원 콘텐츠 형식은 415입니다.

| 입력 | 의미 |
|---|---|
| `proposal.give`, `proposal.receive` | 분석을 요청한 사용자 관점에서 주는 쪽과 받는 쪽. 항목은 `item_id`, `quantity`이며 같은 ID의 줄은 합산 |
| `user`, `counterparty` | 게임·시뮬레이션에서 제공한 레벨, 인계 ID 설정 여부, GP 잔액, 아이템별 보유 수량과 게임에서 확인한 교환 가능 표시(`tradeability`), 선택적 위시리스트. 누락·null은 미확인. 인계 ID 값 자체는 받지 않음 |
| `profile_origin` | `synthetic`, `user_reported`, `unknown` 중 하나. 프로필은 요청자가 제공하며 서버가 게임 계정을 조회하지 않음 |
| `counterparty.rules` | 구조화한 상대 마이룰. null은 미확인이고 빈 배열은 입력자가 명시한 규칙 없음. 상대가 받는 아이템은 `proposal.give` |
| `are_friends`, `evaluated_at` | 친구 여부와 타임존을 포함한 평가 시각. `evaluated_at`은 필수 |
| `request_state`, `requested_at` | 새 제안은 `draft`. 아직 응답이 없는 실제 요청은 `awaiting_recipient`와 전송 시각을 입력. 이미 응답이 오면 `responded`. 모르면 `unknown` |
| `context_query`, `explanation_mode` | 선택적 한국어·일본어·영어 검색어와 `template` 또는 `ai`. 모델을 호출하지 않는 기본 경로는 `template` |

마이룰은 `id`, `kind`, `strength`를 갖습니다. `strength`는 필수 조건 또는 금지를 나타내는 `required`와 선호를 나타내는 `preferred`를 지원합니다. `profile_text`는 사용자가 제공한 원문이며 화면에서 확인할 수 있습니다. 해석하기 어려운 조건은 `unparsed`에 둡니다. 지원 연산은 동일 희귀도 구성(`same_rarity`), 동일 총수량(`same_quantity`), 상대 위시리스트에 있는 아이템만(`wishlist_only`), 양쪽 아이템의 절대 위시 차이(`max_wish_gap`, 1:1, 정수 `value`), 상대가 받는 모든 아이템의 판매 상태(`received_sale_status`), 획득 경로(`received_acquisition_route`), 금지 아이템 ID(`forbid_received_item`)입니다. 마지막 세 연산에는 `value` 문자열을 전달합니다.

| 출력 | 의미 |
|---|---|
| `validation.official_status` | `blocked`, `unknown`, `passed_on_inputs`. 실패 우선, 이후 미확인 우선. 통과는 제공된 정보에서 확인 가능한 조건에 한함 |
| `validation.preference_status` | `required_mismatch`, `unknown`, `preference_mismatch`, `matched`, `none_provided`. 필수 위반, 미확인, 선호 불일치 순으로 우선 |
| `validation.checks` | 공식·마이룰 검사별 코드, 상태, 메시지, 출처 ID와 세부 값 |
| `comparison` | 실제 비교 입력과 관측일, 희귀도 구성·수량, 방향이 있는 주의 요인. `review_status`는 `review`, `limited_data`, `no_flag` |
| `evidence` | 항목별 출처와 코퍼스 검색 근거. 근거 유형, URL, 확인일, 관점 차이를 포함 |
| `explanation` | 검증 및 비교 결과를 인용하는 사용자 설명. AI 모드는 필수 검증 문장을 유지하며 검색한 관점과 후속 행동을 선택하며 호출 오류 시 기본 설명으로 돌아갑니다 |
| `meta` | API 버전, 규칙 버전, 카탈로그·코퍼스 해시, 프로필 출처, 평가 시각 |

### 판정 기준과 관측 범위

- 일반 교환의 레벨 10, 인계 ID 등록, 친구 상태, 중복 보유, 아이템당 30GP와 무응답 24시간은 공식 도움말 기준입니다. 중복은 교환한 뒤 한 개를 남긴다고 해석해 동일 ID의 요청 수량 + 1개 보유가 필요한 것으로 계산합니다. 양쪽 GP는 각자 보내는 수량으로 계산합니다. [공식 도움말](https://livly.zendesk.com/hc/en-us/articles/5080628022681-How-do-I-trade)
- 공식 도움말의 최대 8개 집계 범위는 문구만으로 확정하기 어렵습니다. 한쪽에서 8개를 초과하면 실패, 합계만 초과하면 미확인으로 반환합니다. 게임에서 이 구간을 확인할 때까지 합계 9 이상을 확정 통과시키지 않습니다. [공식 도움말](https://livly.zendesk.com/hc/en-us/articles/5080628022681-How-do-I-trade)
- 이 Orca 스냅숏의 100개 항목 모두 교환 가능 여부가 비어 있습니다. 요청의 `tradeability`에 게임에서 확인한 표시가 없으면 해당 판정은 미확인입니다. 다른 공식 조건에서 실패가 있다면 종합 상태는 실패입니다. 위시 수는 같은 관측일의 1:1 아이템만 비교하고, 수량이 다른 교환에는 구성과 출처만 보여 줍니다. 판매 상태는 판매 시작·종료일이 있으면 평가일(한국 날짜) 기준으로 다시 계산하고, 기간이 없으면 스냅숏 기준일과 평가일이 같을 때만 사용합니다.
- 1:1에서 내 아이템의 희귀도가 더 높거나, 같은 희귀도·획득 그룹·카테고리·판매 상태에서 위시 수가 두 배 이상 차이 나는 경우 이를 재확인 신호로 표시합니다. 두 배 기준은 MVP 내부 표시 조건입니다. 교환 금지, 정가, 사기 판정이나 성사 확률로 변환하지 않습니다.
- 출처의 교환비, 단종 가중치와 야미 환산은 발언의 범위를 포함해 검색합니다. 규칙 코드에는 반영하지 않습니다. 시뮬레이션 결과는 팀 실험 지표로만 사용합니다.

## 실행

이 디렉터리에서 실행합니다.

```sh
python3 -m exchange_engine.server --port 8000
curl -sS http://127.0.0.1:8000/v1/analyze -H 'Content-Type: application/json' --data-binary @examples/real_trade.json
python3 -m unittest discover -s tests -v
python3 -m exchange_engine.evaluate
```

HTTP 계약은 `GET /v1/schema/request`, `GET /v1/schema/response`, `GET /v1/schema/error`로도 조회할 수 있습니다.

시뮬레이터에서는 같은 JSON 계약으로 직접 호출하거나 HTTP를 사용할 수 있습니다.

```python
import json
from pathlib import Path
from exchange_engine import TradeEngine

engine = TradeEngine.from_files()
payload = json.loads(Path("examples/real_trade.json").read_text(encoding="utf-8"))
result = engine.analyze(payload)
print(result["validation"]["official_status"])
```

기본 카탈로그는 `../dataset/items.json`(v2)의 Orca Games 실아이템 100종을 MVP 필드로 변환한 스냅숏입니다. 가이드와 예시의 합성 프로필은 JSON에서 `synthetic`으로 표시합니다. 합성 평가 아이템은 테스트 전용입니다. 데이터셋 v2의 `items.json`은 변환 없이 서버에 직접 연결할 수도 있습니다.

```sh
python3 -m exchange_engine.server --catalog ../dataset/items.json
```

AI 경로는 `OPENAI_API_KEY`와 계정에서 사용할 수 있는 `LIVLY_OPENAI_MODEL`을 서버 환경에 설정하고, 요청에 `"explanation_mode": "ai"`를 전달합니다. 모델에는 출처 요약과 검증된 문장 후보, few-shot이 전달됩니다. 원문 프로필, 인벤토리, 인계 정보와 사용자 검색어는 전송하지 않습니다. 모델이 만든 임의 문장은 응답에 들어가지 않습니다. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

서버의 기본 바인딩은 로컬 호스트입니다. 시뮬레이션에는 템플릿 모드를 사용하고, 웹 UI나 캐릭터는 `explanation.sections` 및 `evidence`를 렌더링하면 됩니다.
