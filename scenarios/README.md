# 교환 시나리오 (TradeScenario v1.1)

`dataset/items.json`의 실제 아이템 100종으로, 여러 페르소나가 평가할 교환 상황을 자동 생성합니다. **수락·거절·보류 레이블과 페르소나는 만들지 않습니다.**

## 파일

| 파일 | 내용 |
|---|---|
| `scenarios.jsonl` | 정상 교환 300건. 공식 조건을 100% 충족 (페르소나 8명 적용 시 2,400건 판단) |
| `sample_scenarios.jsonl` | Pilot 20건 = `scenarios.jsonl`의 앞 20줄 |
| `edge_scenarios.jsonl` | 예외 60건. 공식 조건 위반 30건 + 입력 미확인(null) 30건, 13개 유형 |
| `scenario_schema.json` | 레코드 전체 스키마 (envelope + 엔진 request 스키마 내장) |
| `scenario_generator.py` | 생성기 |
| `scenario_report.py` | 보고서 생성기 → `scenario_report.md`, `scenario_report.json` |
| `test_scenarios.py` | 스키마·참조·공식 조건·Prefix·재현성·레이블 부재 테스트 |

## 실행

저장소 최상위에서 실행합니다. Python 3.11 이상, 표준 라이브러리만 씁니다.

```sh
python3 scenarios/scenario_generator.py                          # 정상 300 + 예외 60
python3 scenarios/scenario_generator.py --count 100 --out /tmp/s100   # 앞 100건과 동일
python3 scenarios/scenario_report.py                             # 분포·결측·중복 보고서
python3 -m unittest discover -s scenarios -p "test_*.py" -v
```

| 인자 | 기본값 | 의미 |
|---|---|---|
| `--count` | 300 | 정상 시나리오 수. Pilot 20 → 100 → 300 순으로 늘려도 앞부분은 그대로 |
| `--seed` | 20261108 | 같은 데이터셋·seed·인자면 결과가 바이트 단위로 같음 |
| `--evaluated-at` | 2026-11-08T12:00:00+09:00 | items.json 위시 관측일과 같은 시점. 판매 중·종료를 이 날짜로 판정 |
| `--violations` / `--unknowns` | 30 / 30 | 예외셋 크기 |
| `--dataset` | dataset/items.json | 아이템 데이터셋 (v2 형식) |
| `--out` | scenarios/ | 출력 폴더 |

## 레코드 구조

> 팀 공통 v1.1 정의를 받지 못해 아래처럼 정했습니다. 팀 정의가 있으면 `scenario_schema()`와 `record()` 함수만 맞추면 됩니다.

| 필드 | 내용 |
|---|---|
| `schema_version` | `trade_scenario/1.1` |
| `scenario_id` | 정상 `S0001`~, 예외 `E0001`~. 순번이라 Prefix가 바뀌지 않음 |
| `group_id` | 같은 아이템 조합이면 방향과 관계없이 같은 값. **train/test 분할은 group_id 단위로** |
| `orientation`, `pair_of` | `base` 또는 `reversed`. 방향 반전이면 원본의 scenario_id |
| `track`, `track_detail` | 정상은 `valid` / null. 예외는 `official_violation` 또는 `official_unknown`과 세부 유형 |
| `request` | 엔진 요청 그대로. `TradeEngine.analyze(request)`에 바로 넣을 수 있음 |
| `tags` | 표본 관리용 (아래). 페르소나·정답 없음 |
| `history` | 과거 교환 이력 자리. 지금은 모두 null |
| `provenance` | 생성기 버전, seed, 평가 시각, 데이터셋 경로와 sha256, `profiles: synthetic` |

## 생성 방식

1. **후보 풀**: 전략 10종(무작위, 같은 희귀도, 같은 경로, 나무끼리, 나무 대 일반, 위시 유사, 저위시 묶음 대 고위시 단일, 판매 중 대 종료, 희귀도↑·위시↓, 야미 대 기타)으로 아이템 조합 1,600개를 만들고, 조합마다 위시리스트·로컬 룰 상황을 3가지씩 붙입니다. 풀 크기는 `--count`와 무관합니다.
2. **누적 편차 최소화**: 한 건씩 고를 때마다, 지금까지의 누적 분포가 목표 비율에 가장 가까워지는 후보를 고릅니다. 핵심 4개 축(shape, wishlist_state, rule_status, wish_relation)은 균등하게, 그 2차원 교차표 6개는 가능한 칸끼리 균등하게 맞춥니다. 희귀도·경로·판매 상태·나무 여부·묶음 패턴·경계 태그·룰 종류·자유 문구·위반 강도는 보조 목표입니다. 아직 안 쓴 아이템에는 가산점을 줘서 100종을 모두 씁니다.
3. **Prefix 안정성**: 선택이 앞부분에만 의존하므로 앞 20건(Pilot)과 앞 100건은 `--count`를 늘려도 바뀌지 않습니다. Pilot에서 받은 페르소나 판단을 100건, 300건에서 그대로 재사용할 수 있습니다.
4. **방향 반전 쌍**: 10번째 자리마다 앞에서 고른 조합의 방향을 뒤집은 쌍을 넣습니다(300건 중 30쌍). 같은 group_id를 갖고 `pair_of`로 원본을 가리키며, 위시리스트·룰 상황은 새로 정합니다. 그 외에는 같은 조합이 두 번 나오지 않습니다.
5. **예외셋**: 정상 시나리오를 만든 뒤 공식 조건 하나만 깨뜨리거나 입력 하나만 null로 바꿉니다. 13개 유형을 4~5건씩 고르게 넣습니다.

## 정상셋 보장 사항

- 양쪽 모두 레벨 10 이상, 인계 ID 등록, 친구, 보내는 수량 × 30GP 이상, 보내는 아이템 보유량 ≥ 수량 + 1, 교환 가능 표시 true, 양쪽 합계 8개 이하
- 같은 아이템을 양쪽에 넣지 않음. 아이템 결측 필드는 null 그대로 유지
- `user.wishlist`는 항상 있음 (받을 아이템 포함). 상대 위시리스트는 일치 / 부분 일치 / 불일치 / 미확인(null)
- 로컬 룰은 0~2개. 없음 / 충족 / 위반 / 불명. 충족·위반은 엔진의 룰 판정 함수로 확인해서 만듦
- 자유 문구 룰(unparsed)은 거래에 들어간 아이템에 맞는 문구를 씀: 나무는 나무끼리만 교환해요, 야미는 dd 기준으로 봐요, 바자 아이템은 바자끼리 우선, 폐반 우대해요, 구성 보고 판단할게요, 같은 테마끼리 우선이에요, 위시 차이가 크면 사양할게요
- 상대가 위시리스트에 넣은 아이템을 금지 룰로 막는 자기모순 0건

## tags

| 태그 | 값 |
|---|---|
| `shape` | 1:1, 1:N, N:1, N:M (보내는 수량 : 받는 수량) |
| `wishlist_state` | match, partial, none, unknown |
| `rule_status` | none, satisfied, violated, unknown |
| `wish_relation` / `wish_direction` | 양쪽 위시 합계 비율 1.5배 미만 similar, 3배 미만 moderate_gap, 그 이상 large_gap / 어느 쪽이 높은지 |
| `rarity_relation` | same_composition, same_rarity_diff_quantity, different |
| `route_relation` | same, different, mixed |
| `sale_relation` | both_on_sale, both_ended, on_sale_vs_ended, non_period_only, with_non_period |
| `tree_mix` | tree_only, general_only, tree_and_general |
| `bundle_pattern` | none, low_bundle_vs_high_single (같은 희귀도 안에서 위시 하위 아이템 여러 개 대 상위 아이템 하나) |
| `boundary` | 페르소나 판단이 갈릴 만한 지점: 희귀도와 위시가 반대 방향, 같은 희귀도인데 위시 차이 큼, 판매 종료 대 판매 중 + 위시 차이, 경로만 다름, 수량 대 인기, 한쪽만 야미, 선호 룰만 위반, 나무 자유 문구 룰 |
| `rule_kinds`, `rule_strengths` | 들어간 룰 종류와 강도 |
| `track`, `track_detail` | envelope와 같은 값 (필터링 편의) |

## 한계

- 프로필(레벨, GP, 인벤토리, 위시리스트, 로컬 룰)은 모두 합성입니다.
- 데이터셋에서 11/8 기준 판매 중인 아이템이 17종뿐이라, 양쪽 모두 판매 중인 조합은 상대적으로 적습니다.
- 보고서의 "엔진 정합성"은 입력이 설계대로 만들어졌는지 확인하는 값이며 판단 레이블이 아닙니다. 시나리오 파일에는 엔진 결과를 기록하지 않습니다.
