# 리블리 아일랜드 AI 교환 도우미

ENSAPIA × 가천대학교 AI 해커톤 · 팀 위대한숲웨팟 · 비공식 팬 프로젝트

[![Release QA](https://github.com/gshark1348/Ensapia-Hakathon-AmazingSWTeam/actions/workflows/q6-release.yml/badge.svg?branch=main)](https://github.com/gshark1348/Ensapia-Hakathon-AmazingSWTeam/actions/workflows/q6-release.yml)

> 교환의 설렘은 유지하고, 교환의 부담은 줄인다.

이용자가 직접 고른 교환 제안을 규칙 검사와 학습 모델로 살펴보고, 도우미 캐릭터가 근거와 함께 조언하는 웹 서비스다. 서비스가 동작하는 동안에는 LLM을 호출하지 않으며 API 키가 필요 없다.

<p align="center">
  <img src="qa/final/screenshots/01_desktop_boot.png" alt="교환 도우미 첫 화면: 도우미 캐릭터, 시연용 프리셋, 교환 제안 입력" width="760">
</p>

## 프로젝트 소개

### 해결하려는 문제

리블리 아일랜드의 아이템 교환에는 공식 시세가 없다. 희귀도, 위시 수, 획득 경로, 판매 종료 여부 가운데 무엇을 중요하게 보는지는 이용자마다 다르고, 저마다 정해 둔 교환 기준(마이룰)도 제각각이다. 신규 이용자는 이 기준을 알기 어려워 제안을 보내기 전부터 부담을 느끼고, 거절당해도 이유를 알기 어렵다.

### 접근과 차별점

어려움을 없애려고 교환을 자동화하면 상대를 찾고 조건을 맞춰 보는 재미까지 사라진다. 그래서 이 프로젝트는 교환을 대신하지 않고, 이용자가 고른 제안을 함께 살펴본다.

| | 기존 교환 방식 | 교환 도우미 |
| --- | --- | --- |
| 가치 판단 | 커뮤니티 관행을 직접 찾아 익힌다 | 서로 다른 가치관 8종이 같은 제안을 어떻게 볼지 한 화면에서 보여 준다 |
| 규칙 확인 | 공식 조건과 상대 마이룰을 직접 대조한다 | 확인된 위반을 규칙 검사로 먼저 걸러 내고 근거를 표시한다 |
| 교환 결과 | 혼자 받아들인다 | 사전 판단과 함께 기록하고 캐릭터가 같이 반응한다 |
| 최종 결정 | 이용자 | 이용자. 자동 매칭, 시세 산정, 자동 교환은 만들지 않는다 |

화면의 판단은 합성 데이터로 학습한 모델의 참고 정보이며 실제 교환 성사 확률이 아니다.

## 주요 기능

| 기능 | 내용 |
| --- | --- |
| 교환 아이템 비교 | 실제 아이템 100종의 희귀도, 위시 수, 획득 경로, 판매 상태를 나란히 비교한다. 가격이나 교환비로 환산하지 않는다 |
| 공식 조건·마이룰 검사 | 공식 교환 조건과 상대의 필수 마이룰을 결정적 규칙으로 확인한다. 통과, 어긋남, 미확인을 구분하고 모르는 값은 추측하지 않는다 |
| 8종 페르소나 판단 | 희귀도 우선형, 위시 카운트 우선형 등 가상 성향 8종이 같은 제안을 수락·거절·유보 중 어떻게 볼지 추론한다 |
| Bayesian 개인화 | "나라면 이 구성을 선택해요 / 선택하지 않아요" 피드백으로 8종 관점의 혼합 가중치를 브라우저 세션별로 갱신한다 |
| 캐릭터 상호작용 | 도우미 캐릭터가 분석 중, 기대, 주의, 기쁨, 놀람, 위로 상태로 조언하고, 사전 판단과 실제 결과의 조합에 따라 다르게 반응한다 |
| 교환 결과 기록 | 대기, 수락, 거절, 완료, 취소, 만료를 분석과 함께 기록한다. 결과만으로 성향을 학습하지는 않는다 |

<p align="center">
  <img src="qa/final/screenshots/03_desktop_preference_after_accept.png" alt="피드백 1건 뒤 8종 성향 가중치가 바뀐 '나의 교환 성향' 패널" width="520">
</p>

## 시스템 아키텍처

```mermaid
flowchart TB
  subgraph OFF["오프라인: 데이터 생성과 모델 학습 (LLM은 이 단계에서만 사용)"]
    direction LR
    A["실제 아이템 100종<br/>dataset/"] --> B["교환 시나리오 300개<br/>scenarios/"]
    B --> C["Persona Teacher<br/>Claude Opus 5.5, 8종 관점<br/>agents/"]
    C --> D["합성 레이블 2,400개<br/>수락 / 거절 / 유보"]
    D --> E["특징 추출 112개<br/>선택 후 92개<br/>ml/features.py"]
    E --> F["Student 학습<br/>Persona × Feature LR<br/>ml/train.py"]
    F --> G[("models/<br/>v2 기본, v1 롤백")]
  end
  subgraph ON["온라인: 웹 서비스 (실시간 LLM 호출 없음)"]
    direction LR
    U["교환 제안 입력<br/>frontend/"] --> V["계약 검증<br/>contracts/"]
    V --> R["공식 조건·마이룰 검사<br/>결정적 규칙<br/>backend/checks.py"]
    V --> M["ML 추론<br/>8종 Persona 확률<br/>ml/inference.py"]
    M --> S["상대 관점 분석<br/>8종 균등 혼합"]
    R --> S
    M --> P["나의 교환 성향<br/>Bayesian 가중치, 세션별<br/>ml/personalization.py"]
    S --> T["캐릭터 조언과 근거 표시"]
    P --> T
    T --> W["본인 선호 피드백<br/>교환 결과 기록"]
    W -.->|수락·거절 피드백| P
  end
  OFF -->|"학습된 모델 파일, SHA-256 확인 후 로딩"| ON
```

두 파이프라인을 잇는 것은 `models/`의 모델 파일 하나다. 오프라인에서 학습해 저장한 파일을 서비스가 시작할 때 해시를 확인하고 불러온다.

- **오프라인 파이프라인**: 실제 아이템으로 교환 시나리오를 만들고, LLM Teacher가 8종 페르소나 관점에서 판단한 합성 레이블로 작은 Student 모델을 학습한다.
- **온라인 파이프라인**: 요청은 공통 계약(`contracts/`)으로 검증된 뒤 규칙 검사와 ML 추론으로 나뉜다. 상대 관점 분석은 8종 관점을 균등하게 섞고, "나의 교환 성향"은 본인이 준 피드백으로 가중치를 갱신한다.
- **규칙과 ML의 분리**: 공식 조건 위반이나 필수 마이룰 위반이 확인되면 모델 출력과 무관하게 0점·부정으로 처리하고 위반 근거를 표시한다. 모델은 규칙을 뒤집을 수 없다. 저장된 시나리오 360개 전부에서 확인했다.
- **실시간 LLM 호출 없음**: 서비스는 22 KB 크기의 학습된 모델 파일과 scikit-learn만 사용한다. 외부 API 비용과 지연이 없다.
- **교체 가능한 모델 경계**: 서비스는 `analyze(trade_request) -> trade_analysis` 호출 하나에만 의존하고, 번들 모델은 SHA-256으로 고정한다.

## 핵심 AI 기술

| 단계 | 내용 |
| --- | --- |
| 데이터셋 | [Orca Games](https://orca-games.net/livly/) 공개 도감의 실제 아이템 100종. 희귀도, 위시 구간, 획득 경로가 고르게 분포하도록 선정 (위시 관측일 2026-11-08) |
| 교환 시나리오 | 정상 300개(독립 교환 그룹 270개)와 규칙 위반·정보 부족 예외 60개 |
| Persona Teacher | Claude Opus 5.5(Claude Code CLI)가 한 번의 요청에서 8종 페르소나 각각의 수락·거절·유보와 이유를 판단 |
| 합성 레이블 | 300 × 8 = 2,400개 (수락 1,309 / 거절 1,008 / 유보 83) |
| Hard-label Knowledge Distillation | Student는 Teacher의 최종 판단만 학습한다. Teacher의 이유 문장과 요인 코드는 레이블 누수를 막기 위해 입력에 넣지 않는다 |
| Feature Engineering | 상대 관점 수치 특징 104개 + 페르소나 원-핫 8개 = 112개. 아이템 ID는 쓰지 않고, 미확인 값은 0이 아닌 결측으로 둔다 |
| Feature Selection | 전체 사용, 상수에 가까운 열 제거, 상관 열 제거, 중요도 상위 선택을 같은 폴드에서 비교. 상수 열 20개를 제거한 92개를 사용 |
| Student 모델 | Persona × Feature Interaction Logistic Regression (L2, C=0.1). 모델 내부 열 935개 |
| 개인화 | 8종 관점의 혼합 가중치를 Bayesian 방식으로 갱신 |

### v1에서 v2로 바꾼 이유

처음 배포한 v1은 모든 페르소나가 같은 기울기를 쓰고 페르소나마다 상수 하나만 달랐다.

```
v1: z(k, p) = w(k)·x + b(k, p)
v2: z(k, p) = (w(k) + v(k, p))·x + b(k, p)
```

v1에서는 두 페르소나 사이의 차이가 모든 교환에서 같다. 독립 QA에서 이 구조 때문에 어떤 제안에서든 같은 페르소나만 유리해지고, 피드백을 줘도 개인화 효과가 거의 없다는 것을 확인했다(피드백 10개 후 +0.11%p). v2는 페르소나별 기울기 편차 `v(k, p)`를 추가하고 L2 규제로 공통 기울기 쪽으로 줄여, 적은 데이터에서도 페르소나마다 교환 조건에 다르게 반응하도록 했다.

모델 선택은 개발 데이터의 그룹 교차검증에서만 했고, 선택 규칙은 실험을 실행하기 전에 코드에 적어 두었다. v1 파일은 그대로 두었으며 환경 변수 하나로 되돌릴 수 있다.

### Bayesian Personalization

```
w_i ∝ (0.95·w_i + 0.05/8) · max(0.02, L_i)^0.5
L_i = P_i(d) / (P_i(수락) + P_i(거절))
```

화면에서는 수락 또는 거절만 답할 수 있으므로, 우도 `L_i`를 "결정을 내렸다"는 조건에 맞춰 계산한다(결정 조건부 우도). 3클래스 확률을 그대로 쓰면 유보 확률이 큰 페르소나가 어떤 답에도 가중치를 잃는 편향이 생긴다. 이 변경은 편향을 고치기 위한 것이며 정확도에는 측정 가능한 영향이 없었다. 개인화 개선은 모델 구조 변경에서 나왔다.

## 실험 결과

**아래 수치는 모두 합성 Teacher 판단을 얼마나 잘 재현하는지를 나타낸다. 실제 이용자의 수락 여부를 예측하는 성능이 아니다.**

| 지표 | 기존 v1 | 최종 v2 |
| --- | ---: | ---: |
| Development CV Accuracy | 77.96% | 80.56% |
| Development CV Macro F1 | 71.64% | 70.46% |
| Development CV 소수 판단 재현율 | 32.21% | 62.32% |
| 기존 Holdout 재평가 Accuracy | 82.84% | 84.32% |
| 기존 Holdout 재평가 Macro F1 | 75.10% | 74.89% |
| 기존 Holdout 재평가 Log Loss | 0.495 | 0.391 |
| 개인화 정확도 개선폭 (피드백 10개 후) | +0.11%p | +1.36%p |

- **Development CV**: 개발 그룹 215개(1,928행)에서 그룹 5-Fold를 폴드 시드 5개로 반복한 평균. 모델 선택에는 이 결과만 사용했다.
- **기존 Holdout 재평가**: 학습에 쓰지 않은 55개 그룹(472행). v1 평가에 이미 사용한 집합에 v2를 한 번 적용한 값이므로 **새로운 독립 검증이 아니다.** 정확도 차이의 95% 구간은 −2.8 ~ +5.5%p로 0을 포함하고, 구간이 0을 제외하는 것은 로그 손실뿐이다.
- **소수 판단 재현율**: 한 페르소나의 판단이 그 시나리오의 다수 판단과 다른 경우를 맞춘 비율. 페르소나 간 차이를 얼마나 재현하는지를 나타낸다.
- **개인화 개선폭**: 기존 Holdout 프로토콜(160회 시행)에서 수락·거절 피드백 10개를 준 뒤 균등 가중치 대비 정확도 변화. 피드백 20개에서는 +2.51%p였다.

**Trade-off**

- 판단 유보 성능이 낮아졌다. 유보 F1은 Development CV에서 0.589 → 0.492, 기존 Holdout에서 0.593 → 0.552이며, Macro F1이 약간 낮은 것도 이 때문이다.
- 모든 페르소나의 판단이 같은 시나리오에서는 정확도가 낮아졌다(기존 Holdout 96.6% → 89.8%). v2는 합의 구간의 정확도를 조금 내주고 페르소나 간 차이를 얻은 모델이다.
- 개인화는 평균적인 개선이다. 피드백 10개 뒤 정답 페르소나의 가중치가 가장 큰 경우는 38.8%(우연 12.5%)이고, 160회 중 30회는 균등 가중치보다 나빠졌다. 가중치는 가상 관점의 혼합 비율이며 이용자의 성향을 식별한 결과가 아니다.
- CatBoost는 정확도(83.1%)와 로그 손실이 더 좋았지만 유보를 거의 예측하지 못해(유보 F1 0.075) 채택하지 않았다.

실험 절차, 후보별 수치, 선택 규칙은 [ml/EVALUATION.md](ml/EVALUATION.md)에, 두 모델의 파일과 해시는 [models/README.md](models/README.md)에 있다.

## 서비스 검증

| 항목 | 결과 |
| --- | --- |
| 자동 테스트 | 128건 통과 (ML·계약 88건, 백엔드 40건) |
| 실제 브라우저 E2E | 30건 통과 (데스크톱과 모바일 화면, 성향 버튼 클릭 → API 호출 → 건수·가중치 변화 확인) |
| 시나리오 처리 | 저장된 360개(정상 300 + 예외 60) 전부 처리, 분석 실패 0건, 규칙 위반은 항상 0점 |
| CI | Docker 빌드, v2 모델 컨테이너 기동, Chromium 브라우저 테스트 통과 |
| 분석 API 지연 시간 | Median 6.6 ms, P95 7.8 ms (로컬 서버, 실제 v2 모델, 200회) |

- 최신 CI: [Release QA #49024062037](https://github.com/gshark1348/Ensapia-Hakathon-AmazingSWTeam/actions/runs/49024062037) (`main` `31c8928`, 전 단계 성공). 워크플로 정의는 [.github/workflows/q6-release.yml](.github/workflows/q6-release.yml).
- 독립 QA에서 찾은 문제와 처리 결과는 [QA_REPORT.md](QA_REPORT.md)와 [FINAL_REPORT.md](FINAL_REPORT.md)에, 검증 스크립트·집계 결과·스크린샷은 [qa/final/](qa/final/)에 있다.

## 실행 방법

모든 명령은 저장소 루트에서 실행한다. 번들 모델이 scikit-learn 1.8.0, numpy 2.3.5에 고정되어 있어 Python 3.12를 사용한다. API 키나 외부 서비스는 필요 없다.

### Windows (PowerShell, Python 가상환경)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements.txt -r ml/requirements-runtime.txt
.venv\Scripts\python -m uvicorn backend.release:app --host 127.0.0.1 --port 8000 --workers 1
```

브라우저에서 http://127.0.0.1:8000 을 연다. 정상 기동 여부는 다음으로 확인한다.

- `/api/health` → `{"status":"ok","mode":"model"}`
- `/api/meta` → `"model":{"name":"logistic_interaction","version":"2.0.0","release":"v2",...}`

macOS와 Linux에서는 `python3.12 -m venv .venv` 후 `.venv/bin/python`으로 같은 명령을 실행한다. 세션을 프로세스 메모리에 두므로 워커는 1개로 실행한다.

### Docker

```sh
docker build -t livly-release .
docker run --rm -p 7860:7860 livly-release
```

http://127.0.0.1:7860 에서 접속한다. 이미지 빌드와 컨테이너 기동은 CI에서 매번 검증한다.

### Render 배포

[render.yaml](render.yaml)을 Blueprint로 선택하면 같은 빌드·시작 명령으로 배포된다. 무료 플랜은 유휴 후 첫 요청이 느리고 재시작 시 세션이 초기화된다. **공개 배포 URL은 아직 확정되지 않았다.** 배포 절차와 시연 순서는 [DEPLOYMENT.md](DEPLOYMENT.md)에 있다.

### 이전 모델(v1)로 롤백

코드 변경 없이 환경 변수 `LIVLY_RELEASE_MODEL`로 전환한다. 모델 파일이 없거나, 해시가 다르거나, 값이 잘못되면 서버가 기동을 중단한다(Mock으로 대체하지 않는다).

```powershell
$env:LIVLY_RELEASE_MODEL = "v1"    # PowerShell. 되돌리려면 Remove-Item Env:LIVLY_RELEASE_MODEL
```

```sh
docker run --rm -p 7860:7860 -e LIVLY_RELEASE_MODEL=v1 livly-release
```

Render에서는 서비스 환경 변수에 같은 값을 추가하고 재배포한다.

### 테스트

```powershell
.venv\Scripts\python -m pip install -r ml/requirements.txt -r backend/requirements-dev.txt
.venv\Scripts\python -m unittest discover -s tests -v
.venv\Scripts\python -m unittest discover -s backend/tests -t . -v
```

실행 중인 서버를 실제 브라우저로 확인하는 회귀 테스트는 `pip install playwright` 후 `LIVLY_TEST_URL`을 서버 주소로 지정하고 `python tests/browser_release_smoke.py`를 실행한다(Windows에서 Edge를 쓰려면 `CHROMIUM_PATH`에 `msedge.exe` 경로 지정).

모델 없이 화면만 개발하는 Mock 모드, API 목록, 분석기 교체 방법은 [backend/README.md](backend/README.md)에, 합성 레이블 생성은 [agents/README.md](agents/README.md)에, 모델 학습은 [ml/README.md](ml/README.md)에 있다. 합성 레이블 원본은 저장소에 포함하지 않는다.

## 프로젝트 구조

| 경로 | 역할 |
| --- | --- |
| [dataset/](dataset/) | 실제 아이템 100종, 스키마, 수집·검증 자료 |
| [contracts/](contracts/) | 공통 계약 v1.1 스키마와 검증기, 공식 교환 조건 |
| [scenarios/](scenarios/) | 시나리오 생성기와 정상 300·Pilot 20·예외 60개 |
| [agents/](agents/) | Persona Teacher(단일 평가기), 공통 도메인 지식, 8종 페르소나 설정, 레이블 생성 실행기 |
| [ml/](ml/) | 특징 추출, 모델 정의와 학습, 추론, 개인화, 개발 데이터 전용 비교 실험 |
| [models/](models/) | 학습된 모델 v2(기본)와 v1(롤백), 집계 리포트 |
| [backend/](backend/) | FastAPI 서비스: 계약 검증, 규칙 검사, ML 호출 경계, 세션별 개인화, 결과 기록, 릴리스 진입점 |
| [frontend/](frontend/) | 빌드 없는 HTML·CSS·JS 화면과 도우미 캐릭터 |
| [tests/](tests/), [backend/tests/](backend/tests/) | 자동 테스트 128건과 브라우저 회귀 테스트 |
| [qa/final/](qa/final/) | 최종 검증 스크립트, 집계 결과, 스크린샷 |
| [mocks/](mocks/) | 계약 예제용 합성 입력·출력 |
| `Dockerfile`, `render.yaml`, `.github/workflows/` | 배포 설정과 CI |

주요 문서:

| 문서 | 내용 |
| --- | --- |
| [FINAL_REPORT.md](FINAL_REPORT.md) | 최종 기술 보고서: 수정 내역, 모델 비교, 검증 결과, 발표용 수치 |
| [QA_REPORT.md](QA_REPORT.md) | 독립 QA 보고서 (결함 F-01 ~ F-24) |
| [ml/EVALUATION.md](ml/EVALUATION.md) | 모델 선택 근거, 실험 절차, 개인화 평가, 한계 |
| [models/README.md](models/README.md) | 번들 모델 2종의 구성과 SHA-256 |
| [DEPLOYMENT.md](DEPLOYMENT.md) | 배포, 롤백, 시연 순서, 공개 시 경계 |

## 한계 및 향후 발전 방향

### 한계

- **실제 기업 데이터가 없다.** 실제 교환 요청과 결과 데이터를 확보하지 못해, 모든 레이블은 LLM Teacher가 페르소나를 연기해 만든 합성 판단이다. 실제 이용자에 대한 예측 성능은 측정하지 못했다.
- **합성 데이터의 편향.** 8종 페르소나는 커뮤니티 조사에 근거한 가설이며 실제 이용자 분포가 아니다. 하나의 Teacher 모델이 8종을 모두 판단하므로 페르소나 사이에 같은 편향이 들어갈 수 있다. 유보 레이블은 83개(3.5%)뿐이다.
- **개인화 효과가 제한적이다.** 피드백 10개 후 +1.36%p이며, 한 페르소나에서는 오히려 낮아졌다(−4.4%p). 정답 페르소나를 가려내는 비율도 38.8%에 그친다.
- **이용자 관점은 검증하지 못했다.** 모델은 "제안을 받는 상대"의 관점으로 학습했다. 화면의 "나의 교환 성향"은 요청 방향을 뒤집어 적용한 외삽이며, 이 경로에는 정답 레이블이 없어 정확도를 측정할 수 없다.
- **기존 Holdout을 재사용했다.** 55개 그룹의 작은 집합이고 v1 평가에 이미 사용했다. v2의 Holdout 수치는 새로운 독립 검증이 아니다.
- **시연용 서비스다.** 로그인, 요청 빈도 제한, 영구 저장이 없다. 세션은 서버 메모리에 있어 재시작하면 사라진다.

### 향후 발전 방향

- **모델 교체가 쉬운 모듈형 설계.** 특징 추출, 모델, 추론 계약, 릴리스 고정이 분리되어 있다. 기업의 실제 교환 데이터가 적절한 권한과 개인정보 보호 체계 아래 확보되면, 데이터 규모와 특성에 맞는 ML/DL 모델을 같은 절차로 비교해 교체하고 확률을 보정할 수 있다.
- **모델 선택에 대한 가설.** 합성 레이블 2,400개 규모와 도메인 기반 특징 설계에서는 규제가 있는 선형 모델이 유리했을 가능성이 있다. 이는 데이터 규모를 바꿔 가며 검증한 결과가 아닌 가설이며, 데이터가 늘면 다른 모델이 더 나을 수 있다.
- **실제 운영을 위한 과제.** 계정 연동, 세션과 교환 결과의 영구 저장, 요청 빈도 제한, 실제 결과를 이용한 재학습과 이용자 대상 검증이 필요하다.

## 출처

- 아이템: [Orca Games](https://orca-games.net/livly/) (위시 관측일 2026-11-08). 공개 관측치이며 가격·교환 가능 여부·복각 이력은 미확인 시 null로 유지한다.
- 공식 교환 조건: [contracts/eligibility.md](contracts/eligibility.md).
- 커뮤니티 지식: [agents/domain_knowledge.json](agents/domain_knowledge.json). 개인 의견과 관행, 상충 관점을 보존한다.
- 프로필·시나리오·레이블은 합성 데이터다. 게임 공식 서비스와 연동하지 않으며 공식 아이템 이미지를 사용하지 않는다.
