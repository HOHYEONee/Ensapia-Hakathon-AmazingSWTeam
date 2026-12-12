# 교환 시나리오 보고서

수락·거절·보류 레이블과 페르소나는 포함하지 않습니다.

## 요약

- 정상 시나리오 `scenarios.jsonl` **300건** · Pilot `sample_scenarios.jsonl` 20건 (= 정상의 앞 20건: True) · 예외 `edge_scenarios.jsonl` 60건
- seed `20261108` · 평가 시각 `2026-11-08T12:00:00+09:00` (items.json 위시 관측일과 같음) · 생성기 v2.0.0
- 아이템 데이터셋 sha256 `c86341f7229a07541afbd6330d81ce7291cfbd8db372d0fbc913246014fa7f13`
- 스키마·참조·정상 조건 위반: **0건** · 금지 아이템과 상대 위시리스트 충돌: **0건**
- 엔진 정합성 불일치: **0 / 360** (입력이 설계대로 동작하는지 확인. 레이블 아님)
- 아이템: 300건에서 100/100종, 앞 100건에서 100종 사용 · 아이템당 1~26회
- 중복 제안 0건 · group_id 270개 · 방향 반전 쌍 30쌍 (같은 group_id: True)

## 파일과 재현

| 파일 | 건수 | sha256 |
|---|---:|---|
| `scenarios.jsonl` | 300 | `ed270a1c36e9e73f…` |
| `sample_scenarios.jsonl` | 20 | `56597dbc475ee45c…` |
| `edge_scenarios.jsonl` | 60 | `f1e5494c066952d4…` |

같은 데이터셋·seed·인자로 다시 실행하면 위 해시가 그대로 나옵니다. `--count 100`으로 만든 정상셋은 300건 파일의 앞 100줄과 같습니다.

```sh
python3 scenarios/scenario_generator.py
python3 scenarios/scenario_generator.py --count 100 --out /tmp/s100
python3 scenarios/scenario_report.py
python3 -m unittest discover -s scenarios -p "test_*.py" -v
```

## 핵심 분포 (앞 N건 누적)

### shape

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| 1:1 | 5 | 25 | 76 |
| 1:N | 4 | 24 | 73 |
| N:1 | 5 | 25 | 75 |
| N:M | 6 | 26 | 76 |

### wishlist_state

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| match | 5 | 26 | 77 |
| none | 6 | 26 | 77 |
| partial | 4 | 23 | 69 |
| unknown | 5 | 25 | 77 |

### rule_status

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| none | 6 | 25 | 75 |
| satisfied | 5 | 26 | 74 |
| unknown | 5 | 24 | 75 |
| violated | 4 | 25 | 76 |

### wish_relation

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| large_gap | 7 | 33 | 101 |
| moderate_gap | 6 | 34 | 100 |
| similar | 7 | 33 | 99 |

### wish_direction

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| even | 7 | 33 | 99 |
| give_higher | 4 | 39 | 116 |
| receive_higher | 9 | 28 | 85 |

### rarity_relation

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| different | 9 | 35 | 107 |
| same_composition | 6 | 32 | 92 |
| same_rarity_diff_quantity | 5 | 33 | 101 |

### route_relation

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| different | 7 | 33 | 100 |
| mixed | 6 | 34 | 99 |
| same | 7 | 33 | 101 |

### sale_relation

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| both_ended | 2 | 19 | 56 |
| both_on_sale | 2 | 9 | 27 |
| non_period_only | 4 | 19 | 59 |
| on_sale_vs_ended | 5 | 24 | 72 |
| with_non_period | 7 | 29 | 86 |

### tree_mix

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| general_only | 11 | 51 | 149 |
| tree_and_general | 5 | 29 | 89 |
| tree_only | 4 | 20 | 62 |

### bundle_pattern

| 값 | 20 | 100 | 300 |
|---|---:|---:|---:|
| low_bundle_vs_high_single | 3 | 17 | 52 |
| none | 17 | 83 | 248 |

## 교차 분포 (300건)

1:1과 1:N은 내가 주는 아이템이 하나뿐이라 위시리스트 부분 일치(partial)가 구조적으로 나올 수 없습니다.

### shape x wishlist_state

| 값 | 개수 |
|---|---:|
| 1:1 | match | 25 |
| 1:1 | none | 25 |
| 1:1 | unknown | 26 |
| 1:N | match | 25 |
| 1:N | none | 25 |
| 1:N | unknown | 23 |
| N:1 | match | 13 |
| N:1 | none | 14 |
| N:1 | partial | 35 |
| N:1 | unknown | 13 |
| N:M | match | 14 |
| N:M | none | 13 |
| N:M | partial | 34 |
| N:M | unknown | 15 |

### shape x rule_status

| 값 | 개수 |
|---|---:|
| 1:1 | none | 18 |
| 1:1 | satisfied | 20 |
| 1:1 | unknown | 18 |
| 1:1 | violated | 20 |
| 1:N | none | 18 |
| 1:N | satisfied | 17 |
| 1:N | unknown | 19 |
| 1:N | violated | 19 |
| N:1 | none | 19 |
| N:1 | satisfied | 18 |
| N:1 | unknown | 20 |
| N:1 | violated | 18 |
| N:M | none | 20 |
| N:M | satisfied | 19 |
| N:M | unknown | 18 |
| N:M | violated | 19 |

### shape x wish_relation

| 값 | 개수 |
|---|---:|
| 1:1 | large_gap | 29 |
| 1:1 | moderate_gap | 22 |
| 1:1 | similar | 25 |
| 1:N | large_gap | 24 |
| 1:N | moderate_gap | 25 |
| 1:N | similar | 24 |
| N:1 | large_gap | 24 |
| N:1 | moderate_gap | 26 |
| N:1 | similar | 25 |
| N:M | large_gap | 24 |
| N:M | moderate_gap | 27 |
| N:M | similar | 25 |

### wishlist_state x rule_status

| 값 | 개수 |
|---|---:|
| match | none | 19 |
| match | satisfied | 20 |
| match | unknown | 19 |
| match | violated | 19 |
| none | none | 18 |
| none | satisfied | 19 |
| none | unknown | 19 |
| none | violated | 21 |
| partial | none | 18 |
| partial | satisfied | 16 |
| partial | unknown | 18 |
| partial | violated | 17 |
| unknown | none | 20 |
| unknown | satisfied | 19 |
| unknown | unknown | 19 |
| unknown | violated | 19 |

### wishlist_state x wish_relation

| 값 | 개수 |
|---|---:|
| match | large_gap | 26 |
| match | moderate_gap | 27 |
| match | similar | 24 |
| none | large_gap | 27 |
| none | moderate_gap | 24 |
| none | similar | 26 |
| partial | large_gap | 22 |
| partial | moderate_gap | 24 |
| partial | similar | 23 |
| unknown | large_gap | 26 |
| unknown | moderate_gap | 25 |
| unknown | similar | 26 |

### rule_status x wish_relation

| 값 | 개수 |
|---|---:|
| none | large_gap | 26 |
| none | moderate_gap | 24 |
| none | similar | 25 |
| satisfied | large_gap | 25 |
| satisfied | moderate_gap | 25 |
| satisfied | similar | 24 |
| unknown | large_gap | 25 |
| unknown | moderate_gap | 25 |
| unknown | similar | 25 |
| violated | large_gap | 25 |
| violated | moderate_gap | 26 |
| violated | similar | 25 |

### rarity_relation x wish_relation

| 값 | 개수 |
|---|---:|
| different | large_gap | 27 |
| different | moderate_gap | 39 |
| different | similar | 41 |
| same_composition | large_gap | 41 |
| same_composition | moderate_gap | 15 |
| same_composition | similar | 36 |
| same_rarity_diff_quantity | large_gap | 33 |
| same_rarity_diff_quantity | moderate_gap | 46 |
| same_rarity_diff_quantity | similar | 22 |

### route_relation x rule_status

| 값 | 개수 |
|---|---:|
| different | none | 21 |
| different | satisfied | 28 |
| different | unknown | 24 |
| different | violated | 27 |
| mixed | none | 27 |
| mixed | satisfied | 21 |
| mixed | unknown | 25 |
| mixed | violated | 26 |
| same | none | 27 |
| same | satisfied | 25 |
| same | unknown | 26 |
| same | violated | 23 |

### tree_mix x shape

| 값 | 개수 |
|---|---:|
| general_only | 1:1 | 49 |
| general_only | 1:N | 33 |
| general_only | N:1 | 31 |
| general_only | N:M | 36 |
| tree_and_general | 1:1 | 17 |
| tree_and_general | 1:N | 24 |
| tree_and_general | N:1 | 27 |
| tree_and_general | N:M | 21 |
| tree_only | 1:1 | 10 |
| tree_only | 1:N | 16 |
| tree_only | N:1 | 17 |
| tree_only | N:M | 19 |

## 경계 사례 태그

한 시나리오에 여러 개가 붙을 수 있습니다. 정답이 아니라 페르소나 판단이 갈릴 만한 지점 표시입니다.

| 값 | 개수 | 비율 |
|---|---:|---:|
| ended_vs_on_sale_with_wish_gap | 43 | 14% |
| matched_except_route | 34 | 11% |
| only_preference_rule_broken | 39 | 13% |
| quantity_vs_popularity | 52 | 17% |
| rarity_and_wish_point_opposite_ways | 28 | 9% |
| same_rarity_large_wish_gap | 27 | 9% |
| tree_local_rule_unparsed | 18 | 6% |
| yami_on_one_side | 47 | 16% |

## 로컬 룰

### 종류

| 값 | 개수 |
|---|---:|
| forbid_received_item | 40 |
| max_wish_gap | 30 |
| received_acquisition_route | 39 |
| received_sale_status | 40 |
| same_quantity | 35 |
| same_rarity | 33 |
| unparsed | 43 |
| wishlist_only | 36 |

### 시나리오당 개수

| 값 | 개수 | 비율 |
|---|---:|---:|
| 0 | 107 | 36% |
| 1 | 90 | 30% |
| 2 | 103 | 34% |

### 위반 시나리오의 위반 강도

| 값 | 개수 |
|---|---:|
| preferred | 41 |
| required | 35 |

### 자유 문구 룰 (unparsed)

| 값 | 개수 |
|---|---:|
| 나무는 나무끼리만 교환해요 | 18 |
| 위시 차이가 크면 사양할게요 | 5 |
| 폐반 우대해요 | 5 |
| 같은 테마끼리 우선이에요 | 4 |
| 야미는 dd 기준으로 봐요 | 4 |
| 구성 보고 판단할게요 | 4 |
| 바자 아이템은 바자끼리 우선 | 3 |

## 예외셋

공식 조건 하나만 깨뜨리거나(violation), 입력 하나만 null로 둡니다(unknown).

| 값 | 개수 |
|---|---:|
| official_unknown / combined_over_8 | 5 |
| official_unknown / friendship_missing | 5 |
| official_unknown / gp_missing | 5 |
| official_unknown / inventory_missing | 5 |
| official_unknown / level_missing | 5 |
| official_unknown / tradeability_missing | 5 |
| official_violation / gp_insufficient | 5 |
| official_violation / item_not_tradeable | 4 |
| official_violation / level_below_10 | 5 |
| official_violation / no_duplicate_left | 4 |
| official_violation / not_friends | 4 |
| official_violation / over_8_one_side | 4 |
| official_violation / transfer_not_registered | 4 |

예외셋의 아이템 조합 중 정상셋과 같은 group_id: 2건. 분할 시 정상·예외를 함께 group_id로 묶으세요.

## 결측(null) 필드

### 정상셋

정상셋의 null은 상대 위시리스트 미확인, 로컬 룰 미제공, 요청 시각(draft)처럼 의도된 값입니다.

| 경로 | 횟수 |
|---|---:|
| `$.counterparty.rules` | 32 |
| `$.counterparty.wishlist` | 77 |
| `$.requested_at` | 300 |

### 예외셋

| 경로 | 횟수 |
|---|---:|
| `$.are_friends` | 5 |
| `$.counterparty.gp_balance` | 4 |
| `$.counterparty.hom_level` | 2 |
| `$.counterparty.inventory` | 3 |
| `$.counterparty.rules` | 2 |
| `$.counterparty.tradeability` | 2 |
| `$.counterparty.wishlist` | 15 |
| `$.requested_at` | 60 |
| `$.user.gp_balance` | 1 |
| `$.user.hom_level` | 3 |
| `$.user.inventory` | 2 |
| `$.user.tradeability` | 3 |
