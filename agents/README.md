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

### Claude Code CLI (구독 계정)

해커톤 제공 Claude Team 계정으로 Claude Code에 로그인한 상태에서 실행한다. 별도 API 키나 SDK는 사용하지 않는다. 해커톤 운영자 및 조직의 반복 호출 허용 범위와 사용량 한도를 준수한다. API 키 등 외부 인증/프로바이더 환경변수가 있으면 실행을 중단한다. 조직 설정은 변경하지 않는다.

Python이 native claude.exe를 직접 실행하므로 PowerShell 5.1의 빈 문자열 인자 문제가 발생하지 않는다. 시나리오마다 새 세션과 임시 작업 폴더를 사용하고 프롬프트를 UTF-8로 전달한다. 내장 도구, MCP, Chrome을 사용하지 않도록 요청하며, 반환된 모델과 서버 도구 사용량·turn 수를 확인한다. 세션은 이어받지 않는다. 관리자 정책상 호출이 거부되면 중단한다.

모델은 Opus 5.5, Sonnet 5.5, Fable 5.2, Haiku 5.5를 명시적으로 선택할 수 있다. 기본은 Opus 5.5 + medium, 기본 실행은 1건이다. 모델 ID를 고정하고 응답 모델이 다르면 실패 처리한다. 제출 일정 및 실제 이용자 평가 데이터 부재를 고려해 Teacher는 Opus 5.5 + medium으로 확정했다. 성향의 자연스러운 유연성, 근거 사실성, 필수 마이룰 준수, 사용량을 검토한다. 다수결이나 Opus 일치를 정답으로 간주하지 않는다.

```powershell
python -m pip install -r contracts/requirements.txt
python -m agents.run_pilot --model opus --effort medium --out runs/opus1
python -m agents.run_pilot --model opus --effort medium --limit 20 --out runs/opus20
```

최대 20건 정상 Pilot만 허용한다. 성공 호출마다 8개 레이블 전체를 기록한다. 실패하면 중지하며 임의 abstain으로 대체하거나 자동 재호출하지 않는다. 출력은 synthetic_labels.jsonl, run.json(모델·effort·입력/정책 해시·사용량·CLI 보고 환산 비용·실패 상태), pilot_report.json(분포·일치/불일치)이다. 기존 디렉터리를 덮어쓰지 않는다. CLI가 보고한 환산 비용은 실제 청구 금액과 동일하지 않다. 실제 구독 사용량은 /usage에서 확인한다. Mock 테스트는 실제 계정 접근이나 모델 판단 품질을 입증하지 않는다.

## Q4 전체 합성 레이블 생성

실제 Opus Pilot 20건(160 레이블) 완료 후, 같은 모델·effort·데이터·판단 정책 해시 및 동일 20건 prefix를 확인하여 재사용한다. 기본 경로는 기존 `runs/opus20`이다. 총 300건 중 나머지 280건만 순차 호출한다. 계정의 자동화 허용 범위와 사용량을 준수하며, 제한 또는 실패 시 중지하고 자동 재시도하지 않는다.

```powershell
py -m agents.run_full --pilot runs/opus20 --out runs/full
```

중단 후에는 원인을 해결하고 동일 명령으로 재개한다. `--max-new 30`처럼 한 번에 호출할 신규 건수를 제한할 수도 있다. `checkpoint.json`이 원자적으로 저장되는 기준 데이터이며 이미 저장한 시나리오는 호출하지 않는다. 동시에 같은 출력 디렉터리에서 여러 프로세스를 실행하지 않는다. 강제 종료 후 `.running`이 남으면 실행 중인 생성기가 없는 것을 확인한 뒤에만 해당 잠금 파일을 제거한다. 기존 Pilot 파일은 수정하지 않는다. 체크포인트의 해시/스키마/8개 완결 레이블을 재검증한다. 완료 시 `synthetic_labels.jsonl`, `run.json`, `label_report.json`을 출력한다. 중간 종료 시에도 저장된 그룹을 내보낸다. 최종 300건·2,400개 레이블의 완결성 및 중복을 검증한다. 실제 이용자 수락 확률로 해석하지 않는다.
