# Ensapia-Hakathon-AmazingSWTeam

ENSAPIA 가천대학교 해커톤 · 위대한숲웨팟

## 리블리 아일랜드 AI 교환 도우미

교환 가능한 시나리오를 생성하고, 공통 교환 지식 및 8종 Persona로 판단 이유와 합성 수락/거절/유보 레이블을 생성한다. 합성 판단은 실제 교환 성사율이 아니다.

| 경로 | 역할 |
| --- | --- |
| [dataset/](dataset/) | 실제 아이템 100종과 재현 가능한 수집·검증 자료 |
| [contracts/](contracts/) | 공통 계약 v1.1, 검증기, Q1 공식 조건 |
| [scenarios/](scenarios/) | Q1 정상 300·Pilot 20·예외 60 및 독립 생성기 |
| [agents/](agents/) | 단일 Persona 평가기, 공통 도메인 지식, 8종 설정 |
| [mocks/](mocks/) | 합성 입력·출력 예제 |
| [tests/](tests/) | 계약·평가기 테스트 |
| [backend/](backend/) | Q6 웹 백엔드: 계약 검증, 공식 조건·마이룰 확인, ML 호출 경계, 결과 기록 |
| [frontend/](frontend/) | Q3·Q6 웹 화면과 도우미 캐릭터 |

Q1 생성기 및 데이터 통합 완료. Q5 모델은 개발 예정. 기존 Baseline 실행 엔진은 제거했으며, 필요한 공식 조건·도메인 지식·요청 Schema만 이전했다.

## 실행

Python 3.11 이상, 저장소 루트에서:

```sh
python -m pip install -r contracts/requirements.txt
python -m contracts item dataset/items.json
python -m contracts trade_scenario mocks/scenarios.jsonl
python -m unittest discover -s tests -v
```

웹 서비스 실행·ML 모델 연결·배포는 [backend/README.md](backend/README.md) 참고.

Claude Code CLI 구독 계정 기반 Pilot 실행은 [agents/README.md](agents/README.md) 참고. Q1의 정상 시나리오만 평가한다.

## 출처와 한계

- 아이템: [Orca Games](https://orca-games.net/livly/) (위시 관측일 2026-11-08). 공개 관측치이며 가격·교환 가능 여부·복각 이력은 미확인 시 null로 유지.
- 공식 교환 조건: [contracts/eligibility.md](contracts/eligibility.md).
- 커뮤니티 지식: [agents/domain_knowledge.json](agents/domain_knowledge.json). 개인 의견과 관행, 상충 관점을 보존.
- 프로필·시나리오·레이블은 합성 데이터. 공식 서비스 연동 없음.
