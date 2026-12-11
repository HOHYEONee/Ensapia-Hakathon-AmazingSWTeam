# 데이터 사전 (`DATA_DICTIONARY.md`)

본 문서는 `items.json`, `sample_items.json`, `items.csv`에 포함된 모든 메타데이터 필드의 의미, 자료형, 출처 구분(`raw` / `derived`), 결측 허용 여부 및 파생 계산 방식을 정의한다.

- **단일 출처**: Orca Games - リヴリー ウィッシュ数図鑑 (`https://orca-games.net/livly/`)
- **원본 데이터 관측일 / 공통 계산 기준일**: `2026-11-08`
- **결측치 원칙**: 원본 페이지에서 확인되지 않는 값은 임의로 생성하지 않고 `null`로 저장한다.

## 1. 기본 정보

| 필드명 | 자료형 | 구분 | Null 허용 | 설명 및 파생 방식 |
|---|---|---|:---:|---|
| `item_id` | `string` | `derived` | X | 고유 식별자. `{category_key}/{item_index:05d}` 형식 (예: `island_tree/00051`). |
| `name_ja` | `string` | `raw` | X | Orca Games 상세 페이지 `<h1>`에서 추출한 일본어 원본 아이템명. |
| `name_ko` | `string \| null` | `derived` | O | 일본어 원본명을 한국어로 번역한 명칭. |
| `name_ko_source` | `string \| null` | `derived` | O | 한국어 명칭 출처 구분 (`"official"` \| `"translated"` \| `null`). 본 데이터셋은 번역명임을 `"translated"`로 명시. |
| `image_url` | `string (URI)` | `raw` | X | 상세 페이지 원본 이미지 URL (`img/400/...webp`). 이미지 파일 자체는 재배포하지 않음. |
| `thumbnail_url` | `string (URI)` | `raw` | X | 목록용 썸네일 이미지 URL (`img/160/...webp`). |
| `description_ja` | `string \| null` | `raw` | O | 상세 페이지 `section.desc`에서 추출한 일본어 설명문. |
| `rarity` | `string` | `derived` | X | 정규화된 희귀도 (`"SR"`, `"R"`, `"N"`). 원본 `なし`(코드 0)를 `"N"`으로 정규화. |
| `rarity_raw` | `string` | `raw` | X | Orca Games 원본 표기 (`"SR"`, `"R"`, `"なし"`). |
| `major_category` | `string` | `raw` | X | 대분류 (`"Island"`, `"Hom"`, `"Livly"`). `Fruit` 제외. |
| `sub_category_ja` | `string` | `raw` | X | 원본 일본어 세부 카테고리 경로 (예: `洋服 / ワンピ`, `ツリー`). |
| `category_key` | `string` | `raw` | X | Orca Games 내부 카테고리 키 (예: `hom_onepiece`, `island_tree`). |
| `normalized_category` | `string` | `derived` | X | 8개 표준 카테고리 (`Island - 나무`, `Island - 배경`, `Island - 기타 장식`, `Hom - 헤어`, `Hom - 얼굴`, `Hom - 의상`, `Hom - 액세서리`, `Livly - 액세서리`). |

## 2. 위시 카운트 관련 정보

| 필드명 | 자료형 | 구분 | Null 허용 | 설명 및 파생 방식 |
|---|---|---|:---:|---|
| `wish_count_current` | `integer \| null` | `raw` | O | 최근 관측일(`2026-11-08`) 기준 위시 카운트. |
| `wish_count_previous` | `integer \| null` | `raw` | O | 직전 관측일(`2026-10-11`) 기준 위시 카운트 (`前回比` 파싱). |
| `wish_count_delta` | `integer \| null` | `raw` | O | 직전 관측일 대비 위시 카운트 증감량 (`current - previous`). |
| `wish_count_change_rate` | `number \| null` | `derived` | O | 증감률(`%`). `round((delta / previous) * 100, 2)`. |
| `wish_count_trend` | `string` | `derived` | X | 변동 방향 (`delta > 0`: `"rising"`, `== 0`: `"stable"`, `< 0`: `"falling"`, 미확인: `"unknown"`). |
| `wish_count_history` | `array<object>` | `raw` | X | 상세 페이지 추이 SVG(`section.trend`)에서 추출한 `[{date, wish_count}]` 전체 이력. |
| `overall_rank` | `integer \| null` | `raw` | O | 전체 도감(21,338종) 내 위시 카운트 인기 순위. |
| `overall_total_items` | `integer \| null` | `raw` | O | 전체 순위 산출 모수 (`21338`). |
| `previous_overall_rank` | `integer \| null` | `raw` | O | 직전 관측일 전체 순위 (`前回の順位` 파싱). |
| `overall_rank_delta` | `integer \| null` | `raw` | O | 전체 순위 변동폭 (양수 = 상승 ▲, 음수 = 하락 ▼, 0 = 변동 없음). |
| `category_rank` | `integer \| null` | `raw` | O | 해당 세부 카테고리 내 인기 순위. |
| `category_total_items` | `integer \| null` | `raw` | O | 해당 세부 카테고리 내 전체 아이템 수. |
| `wish_percentile_in_rarity` | `number \| null` | `derived` | O | 후보군(21,015종) 중 동일 희귀도 내 위시 카운트 백분위(`0.0`~`100.0`, 동점 평균 순위 적용). |
| `wish_tier_in_rarity` | `string \| null` | `derived` | O | 동일 희귀도 내 백분위 구간 (`low`: 0~33.3, `mid`: 33.3~66.7, `high`: 66.7~100). |
| `wish_observed_date` | `string \| null` | `raw` | O | 최근 위시 카운트 관측일 (`YYYY-MM-DD`). |
| `wish_previous_date` | `string \| null` | `raw` | O | 직전 위시 카운트 관측일 (`YYYY-MM-DD`). |

## 3. 획득 및 판매 관련 정보

| 필드명 | 자료형 | 구분 | Null 허용 | 설명 및 파생 방식 |
|---|---|---|:---:|---|
| `acquisition_channel` | `string` | `derived` | X | 4대 획득 경로 코드 (`regular_gacha`, `limited_bazaar_nuts`, `yami_shop`, `free_promo`). |
| `acquisition_channel_ko` | `string` | `derived` | X | 4대 획득 경로 한국어 명칭 (`일반 가챠`, `한정 판매·바자·너츠`, `야미 상점`, `무료 배포·구매 특전`). |
| `acquisition_subchannel` | `string` | `derived` | X | 세부 획득처 분류 (`mahara_regular_gacha`, `mahara_bazaar`, `gredery_shop`, `livly_creators_shop`, `collab_shop`, `collab_limited_gacha`, `limited_event_gacha`, `yami_shop`, `event_anniversary_gift`, `air_lottery`, `purchase_bonus`, `new_mahara_sample`). |
| `acquisition_evidence` | `string` | `derived` | X | 해당 아이템을 지정 획득 경로·세부분류로 판정한 Orca Games 원본 근거 문구 (`入手方法`, 판매기간, 설명문 명시 문구). |
| `gacha_or_source_name` | `string \| null` | `raw` | O | 상세 페이지 `入手方法` 원본 텍스트. 무료 배포·구매 특전은 `null`. |
| `gacha_page_url` | `string \| null` | `raw` | O | Orca Games 내 가챠/상점 목록 페이지 URL. |
| `sale_start_date` | `string \| null` | `raw` | O | 판매 시작일 (`YYYY-MM-DD`). 야미 상점·무료 배포는 `null`. |
| `sale_end_date` | `string \| null` | `raw` | O | 판매 종료일 (`YYYY-MM-DD`). 야미 상점·무료 배포는 `null`. |
| `sale_status` | `string` | `derived` | X | 기준일(`2026-11-08`) 기준 상태 (`on_sale`, `ended_under_1y`, `ended_over_1y`, `non_standard_period`). |
| `days_since_release` | `integer \| null` | `derived` | O | `reference_date - sale_start_date` (일 단위). |
| `days_since_sale_end` | `integer \| null` | `derived` | O | 판매 종료 아이템에 한해 `reference_date - sale_end_date` (일 단위). |
| `sale_duration_days` | `integer \| null` | `derived` | O | `sale_end_date - sale_start_date` (일 단위). |
| `is_limited` | `boolean \| null` | `derived` | O | 한정 판매·바자·너츠 `true`, 일반 가챠 `false`, 기타 미확정 `null`. |
| `is_free_distribution` | `boolean \| null` | `derived` | O | 유료 가챠·상점·구매 특전 `false`, 설명문상 배포/선물/에어추첨/샘플 명시 `true`, 미확정 `null`. |
| `initial_cost` | `number \| null` | `raw` | O | 최초 획득 비용. Orca Games 미제공으로 전수 `null`. |
| `currency_type` | `string \| null` | `raw` | O | 획득 재화 종류(GP/dd 등). Orca Games 미제공으로 전수 `null`. |
| `purchase_limit` | `integer \| null` | `raw` | O | 구매 수량 제한. Orca Games 미제공으로 전수 `null`. |
| `revival_possible` | `boolean \| null` | `raw` | O | 복각 가능 여부. Orca Games 미제공으로 전수 `null`. |
| `revival_history` | `array \| null` | `raw` | O | 과거 복각 및 재판매 기록. Orca Games 미제공으로 전수 `null`. |
| `tradeable` | `boolean \| null` | `raw` | O | 교환 가능 여부. Orca Games 미명시로 전수 `null`. |
| `tradeable_status` | `string` | `derived` | X | 교환 가능 여부 확인 상태 (`confirmed_tradeable`, `confirmed_non_tradeable`, `unknown`). |

## 4. 출처 및 관리 정보

| 필드명 | 자료형 | 구분 | Null 허용 | 설명 및 파생 방식 |
|---|---|---|:---:|---|
| `detail_url` | `string (URI)` | `raw` | X | Orca Games 개별 아이템 상세 페이지 원본 URL. |
| `data_source` | `string` | `derived` | X | 출처 명칭 및 URL. |
| `source_observed_date` | `string` | `raw` | X | 원본 사이트 관측 기준일 (`2026-11-08`). |
| `reference_date_for_calculations` | `string` | `derived` | X | 판매 상태·경과 일수 계산에 공통 적용한 기준일 (`2026-11-08`). |
| `crawled_at` | `string` | `derived` | X | 상세 페이지 수집 시각 (ISO-8601, KST `+09:00`). |
| `field_provenance` | `object` | `derived` | X | `raw_fields` 배열과 `derived_fields` 배열로 원본/파생 필드를 레코드 내에 명시. |
| `missing_fields` | `array<string>` | `derived` | X | 해당 레코드에서 `null`인 필드명 목록. |
| `notes` | `string \| null` | `derived` | O | 원본 OCR 오타 보존 내역 및 채널별 결측 사유 메모. |
