# Q3·Q6 웹 서비스 (캐릭터 상호작용 · 프론트엔드 · 백엔드)

교환 제안을 도우미 캐릭터와 함께 살펴보는 웹 서비스. 공통 계약 v1.1(`contracts/`)을 그대로 사용하며 Schema를 변경하지 않는다. 외부 LLM·API 키 없이 동작한다.

```
사용자 입력 → TradeRequest → 백엔드(계약 검증 → 공식 조건·마이룰 확인 → 분석기 호출) → TradeAnalysis
           → 캐릭터 상태·대사 → 화면          교환 결과 입력 → TradeResult → 개인화 연동 지점
```

일반 모드(`/`)에서는 TradeRequest를 이용자가 채우지 않는다. 고른 상대의 프로필에서 서버가 만든다.

```
상대·아이템 선택 → 프로필 로드(profiles.py) → 위시리스트 매칭 + 마이룰 해석(myrules.py) → TradeRequest v1.1 + 확장 규칙
              → 위와 같은 파이프라인(service.py) → 캐릭터 대사 선택(companion.py) → 일반 모드 응답(대사만) / 기술 데모 모드(전체 기록)
```

| 화면 | 주소 | 파일 |
| --- | --- | --- |
| 일반 모드 | `/` | `frontend/play.html`, `play.js`, `play.css` |
| 기술 데모 모드 | `/tech` | `frontend/tech.html`, `tech.js`, `tech.css` |
| 이전 분석 화면 | `/classic` | `frontend/index.html`, `app.js`, `styles.css` |

## 실행 (Windows PowerShell, 저장소 루트)

```powershell
py -m venv .venv                      # py가 없으면 python -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements.txt
.venv\Scripts\python -m uvicorn backend.app:app --port 8000
# http://127.0.0.1:8000  (API 문서: /api/docs)
```

가상환경 없이 실행하려면 `py -m pip install -r backend/requirements.txt` 후 `py -m uvicorn backend.app:app --port 8000`. `python` 명령만 있는 환경에서는 `py`를 `python`으로 바꾼다. Python 3.11 이상.

위 명령은 모델 없이 화면을 개발하는 Mock 모드다. 학습된 모델(v2)로 실행하는 최종 서비스는 `backend.release:app`을 사용하며, 설치와 실행 방법은 [루트 README](../README.md#실행-방법)에 있다.

## 구성

| 경로 | 역할 |
| --- | --- |
| `backend/app.py` | FastAPI 라우트, 정적 프론트엔드 제공 |
| `backend/service.py` | 요청 검증 → 확인 → 분석기 → 화면용 응답 조립 |
| `backend/checks.py` | 공식 교환 조건·상대 마이룰 확인 (통과/어긋남/미확인/해당 없음) |
| `backend/comparison.py` | 아이템 비교 관측 (가격·교환비 환산 없음) |
| `backend/analyzers.py` | **ML 호출 경계**, Mock 분석기, 확정 위반 보호 장치 |
| `backend/character.py`, `character.json` | 캐릭터 상태·템플릿 대사, 이름 설정 |
| `backend/presets.py` | 시연용 프리셋 6종 (실제 아이템 + 합성 프로필) |
| `backend/results.py` | TradeResult 기록, 개인화 모듈 전달 지점 |
| `backend/sources.py` | 근거 분류: 공식 규칙/커뮤니티 관행/개인 의견/관측 데이터/입력/프로젝트 해석 |
| `backend/profiles.py`, `demo_profiles.json` | 프로필 출처(시연용 합성 프로필 10개, `LIVLY_PROFILE_PROVIDER`로 교체), 위시리스트 매칭, 프로필 → TradeRequest 조립 |
| `backend/myrules.py` | 자연어 마이룰 → 구조화 규칙. 규칙 기반(LLM·네트워크 없음), 필수/선호·부정·복합 문장·예외 처리. 절 전체가 준비한 표현과 일치할 때만 규칙으로 확정하고, 그 밖의 문장(반대 뜻의 규칙 포함)은 `unparsed` |
| `backend/companion.py` | 일반 모드 캐릭터 대사: 상황별 템플릿, 우선순위에 따른 주제 선택, 취향 질문 빈도, 결과 반응 |
| `backend/game.py` | 일반 모드 API(`/api/game/*`)와 기술 데모 모드 API(`/api/tech/*`), 세션별 교환 기록 |
| `frontend/` | 빌드 없는 HTML·CSS·JS, `frontend/mascot/`은 팀 캐릭터 키트(HD) |

`checks.py`·`comparison.py`는 기존 Baseline 엔진(`engine/exchange_engine/rules.py`, `comparison.py` @ 커밋 `3c05a23`)에서 필요한 부분만 옮겼다. `baseline-engine-v1` 태그는 원격에 아직 없어 커밋 해시로 참조했다.

## API

| 메서드 | 경로 | 내용 |
| --- | --- | --- |
| GET | `/api/health` | 상태와 분석 모드 (`{"status":"ok","mode":"model"}`) |
| GET | `/api/meta` | 분석 모드(mock/model), 응답 중인 모델 이름·버전, 캐릭터 기본 대사 |
| GET | `/api/items` | 실제 아이템 100종 표시용 필드 |
| GET | `/api/presets` | 프리셋별 완성된 TradeRequest |
| POST | `/api/analyze` | 본문: TradeRequest v1.1 → TradeAnalysis v1.1 + 화면용 정보 |
| POST | `/api/preferences` | 본문: `{token, decision}` (`accept` / `reject` / `reset`) → 본인 선호 피드백으로 세션의 성향 가중치 갱신. 모델 모드에서만 동작 |
| POST | `/api/results` | 본문: `{trade_result, trade_analysis, trade_request?}` → 기록·캐릭터 반응. 이력은 브라우저 세션별로 분리 |

화면 전용 정보(확인 목록, 근거, 캐릭터 대사 등)는 `/api/analyze` 응답의 별도 키에 담고 계약 객체(`trade_request`, `analysis`)는 원형 그대로 둔다. 계약 위반 입력은 422, 분석기 실패·계약 밖 출력은 502로 응답하며 결과를 지어내지 않는다.

위 API는 이전 분석 화면(`/classic`)이 쓰며 그대로 유지한다. 일반 모드와 기술 데모 모드는 아래 API를 쓴다.

| 메서드 | 경로 | 내용 |
| --- | --- | --- |
| GET | `/api/game/bootstrap` | 내 프로필(가방, 위시리스트), 교환 상대 목록, 캐릭터 기본 대사, 프로필 출처 표시(`source.connected_to_game: false`) |
| GET | `/api/game/partners/{id}` | 상대의 마이룰 원문(문장별 이해 여부), 위시리스트, 가방, 내 가방의 상대 위시 표시 |
| POST | `/api/game/advice` | 본문: `{partner_id, give, receive}` → 프로필에서 TradeRequest를 만들어 분석하고 캐릭터 대사만 돌려준다 (`companion.lines` 1–2문장, `more`, `can_send`) |
| POST | `/api/game/send` | 본문: `{trade_id}` → 신청 기록(TradeResult `pending`), 조건이 맞으면 취향 질문(`ask`) 포함 |
| POST | `/api/game/preference` | 본문: `{trade_id, answer}` (`like` / `dislike` / `unsure`) → `like`·`dislike`만 `/api/preferences`와 같은 경로로 가중치 갱신 |
| POST | `/api/game/result` | 본문: `{trade_id, result}` → TradeResult 기록과 캐릭터 반응 |
| GET | `/api/tech/trace` | 이 브라우저 세션에서 살펴본 교환의 전체 기록: 프로필 원본, 위시리스트 매칭, 마이룰 해석, 확장 규칙, TradeRequest·TradeAnalysis, 규칙 검사, 8종 판단, 가중치와 변화, 대사 후보와 선택 근거, 결과 기록 |
| POST | `/api/tech/myrule` | 본문: `{text}` → 마이룰 해석 결과 (문장별 판정, 구조화 규칙, 확장 규칙) |
| GET | `/api/tech/profiles` | 합성 프로필 원본과 시연 시나리오 17종 (대표 1:N 교환과 반대 방향 묶음 교환 2종 + 1:1 교환 15종) |

`/api/game/*` 응답은 허용 목록으로 조립한다. 적합도, 가중치, 확률, 페르소나 판단은 이 경로로 나가지 않으며(`backend/tests/test_game_native.py`가 확인) `/api/tech/*`에서만 볼 수 있다.

### 계약에 없는 마이룰의 처리

공통 계약 v1.1의 `personal_rule.kind`는 8종이다(`same_rarity`, `same_quantity`, `wishlist_only`, `max_wish_gap`, `received_sale_status`, `received_acquisition_route`, `forbid_received_item`, `unparsed`). "나무는 나무끼리", "야미템은 안 받아요", "단, 위시템이면 레어도 상관없어요"처럼 여기에 없는 표현은 스키마를 바꾸지 않고 다음과 같이 다룬다.

1. 계약에는 `unparsed` 규칙으로 싣는다. ML 특징 추출은 학습 때와 같은 형태의 입력을 받는다.
2. 같은 규칙 ID로 확장 규칙(`group_match`, `only_group`, `forbid_group`, 계약 규칙 + `unless_wishlist`)을 만들어 `TradeService.analyze(trade_request, extensions)`에 함께 넘긴다.
3. `backend/checks.py`의 기존 마이룰 검사가 확장 규칙을 판정한다. 필수 규칙이 어긋나면 기존과 같은 `rule_conflicts` 경로로 0점·부정 처리된다.

`extensions`를 넘기지 않으면(이전 화면, `/api/analyze`) 동작은 이전과 같다. 위시리스트 이름이 여러 아이템과 겹칠 때 그 후보를 보내는 제안은 "위시템만" 규칙을 위반이 아니라 미확인으로 판정한다.

## 실제 ML 모델 연결 (Q5 → Q6)

호출 계약은 하나다.

```python
def analyze(trade_request: dict) -> dict:   # TradeRequest v1.1 → TradeAnalysis v1.1
```

코드 수정 없이 환경변수로 교체한다.

```powershell
$env:LIVLY_ANALYZER = "패키지.모듈:analyze"     # 함수, 또는 .analyze()를 가진 클래스(시작 시 1회 생성 → 모델 로딩)
.venv\Scripts\python -m uvicorn backend.app:app --port 8000
```

- 미설정이면 Mock 모드이며 화면 상단에 "Mock 모드 · ML 미연동"을 항상 표시한다. Mock은 점수·페르소나 판단을 만들지 않는다(`suitability_score: null`, `assessment: unknown`).
- 모델 출력은 `trade_analysis` 계약으로 검증한다. `agent_results`가 있으면 8종 관점에 그대로 표시하고, `probabilities` 형식이면 기울어진 방향만 표시한다(이유를 만들지 않는다).
- 공식 조건 위반 또는 필수 마이룰 위반이 확인되면 모델 출력과 무관하게 계약 규칙대로 `score 0 / unfavorable / rule_conflicts`를 적용한다.
- 내부 적합도는 화면의 "개발자용 · 공통 계약 원본"에만 보이며 캐릭터 대사·판단 근거로 노출하지 않는다.
- 개인화 모듈: `$env:LIVLY_RESULT_SINK = "패키지.모듈:함수"` → `함수(event)` 호출. `event = {trade_result, trade_analysis, trade_request, recorded_at, origin}`. `origin`은 `user_reported` / `demo_simulated`. `LIVLY_RESULT_LOG=경로.jsonl`을 주면 파일에도 남긴다.

## 테스트

```powershell
.venv\Scripts\python -m pip install -r backend/requirements-dev.txt
.venv\Scripts\python -m unittest discover -s tests -v                  # 계약·ML 88개 (ML 의존성이 없으면 일부 건너뜀)
.venv\Scripts\python -m unittest discover -s backend/tests -t . -v     # 웹 서비스 108개 (기존 40 + 일반·기술 모드 45 + 최종 다듬기 23)
```

`backend/tests/test_game_native.py`의 일부는 번들 v2 모델을 직접 불러 확인하며, ML 의존성이나 모델 파일이 없으면 건너뛴다.

## 배포

- Render(무료): 저장소 연결 후 Blueprint로 `render.yaml` 선택. 무료 플랜은 유휴 후 첫 요청이 느리다.
- 그 외 컨테이너 환경: `Dockerfile` (`PORT` 환경변수 사용, 기본 7860).

## 알려진 한계

- 교환 결과 기록은 프로세스 메모리(최근 500건)에 있고 재시작하면 사라진다.
- 상대의 과거 교환 이력(`counterparty_history`)은 출처가 없어 항상 `null`(미확인)로 보낸다. 내 위시리스트는 일반 모드에서는 내 프로필에서 읽고, 이전 분석 화면에서는 입력 화면이 없어 `null`이다.
- 프로필은 시연용 합성 프로필이다. 게임과 연동하지 않으므로 신청은 실제로 전송되지 않고, 상대의 응답은 시연자가 고르며, 교환이 성사돼도 가방 수량은 바뀌지 않는다.
- 마이룰 해석은 준비한 표현 범위에서만 동작한다. 범위 밖 문장은 `unparsed`(미확인)로 남기고 적용하지 않는다. 아는 단어가 들어 있어도 절 전체를 읽지 못하면 확정하지 않으므로("위시템은 안 받아요", "레어도가 다르면 좋아요") 조금 다르게 쓴 문장도 미확인이 될 수 있다.
- 일반 모드의 교환 기록은 브라우저 세션별로 최근 6건만 메모리에 둔다(기술 데모 모드가 읽는 범위).
- 공통 계약에 교환 방식(지정/자유) 필드가 없어 "아이템을 정한 제안"만 다룬다.
- 캐릭터 이름·말투 설정을 전달받지 못해 이름은 `도우미`, 말투는 존댓말 템플릿으로 두었다.
- 아이템 한국어 이름은 데이터셋의 번역명이며 공식 한국어명이 아니다. 공식 아이템 이미지는 쓰지 않는다.
