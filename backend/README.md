# Q3·Q6 웹 서비스 (캐릭터 상호작용 · 프론트엔드 · 백엔드)

교환 제안을 도우미 캐릭터와 함께 살펴보는 웹 서비스. 공통 계약 v1.1(`contracts/`)을 그대로 사용하며 Schema를 변경하지 않는다. 외부 LLM·API 키 없이 동작한다.

```
사용자 입력 → TradeRequest → 백엔드(계약 검증 → 공식 조건·마이룰 확인 → 분석기 호출) → TradeAnalysis
           → 캐릭터 상태·대사 → 화면          교환 결과 입력 → TradeResult → 개인화 연동 지점
```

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
.venv\Scripts\python -m unittest discover -s backend/tests -t . -v     # 웹 서비스 40개
```

## 배포

- Render(무료): 저장소 연결 후 Blueprint로 `render.yaml` 선택. 무료 플랜은 유휴 후 첫 요청이 느리다.
- 그 외 컨테이너 환경: `Dockerfile` (`PORT` 환경변수 사용, 기본 7860).

## 알려진 한계

- 교환 결과 기록은 프로세스 메모리(최근 500건)에 있고 재시작하면 사라진다.
- 상대의 과거 교환 이력(`counterparty_history`)과 내 위시리스트는 입력 화면이 없어 항상 `null`(미확인)로 보낸다.
- 공통 계약에 교환 방식(지정/자유) 필드가 없어 "아이템을 정한 제안"만 다룬다.
- 캐릭터 이름·말투 설정을 전달받지 못해 이름은 `도우미`, 말투는 존댓말 템플릿으로 두었다.
- 아이템 한국어 이름은 데이터셋의 번역명이며 공식 한국어명이 아니다. 공식 아이템 이미지는 쓰지 않는다.
