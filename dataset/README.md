# 리블리 아일랜드 균형 아이템 데이터셋 (`livly_dataset`)

리블리 아일랜드 Multi-Agent 교환 시뮬레이션을 위해 **Orca Games - リヴリー ウィッシュ数図鑑**(`https://orca-games.net/livly/`)에서 수집·최적화·검증한 실제 게임 아이템 100종 데이터셋과 재현 가능한 전체 파이프라인이다.

## 1. 파일 구성

```text
livly_dataset/
├── items.json                 # 최종 100개 아이템 정규화 메타데이터
├── items_raw.json             # 최종 100개 아이템 원본 추출 메타데이터 (JSON + HTML)
├── items.csv                  # 분석 및 스프레드시트 확인용 CSV (UTF-8-SIG)
├── selected_item_urls.json    # 최종 선정 100개 아이템 상세 페이지 URL 목록
├── schema.json                # 공통 JSON Schema (Draft 2020-12)
├── sample_items.json          # 병렬 개발용 예시 데이터 8종 (4경로 × 3희귀도 × 8카테고리)
├── sampling_report.json       # OR-Tools CP-SAT 최적화 결과 및 목표 대비 편차
├── sampling_report.md         # 팀 공유용 표본 추출 결과 요약 보고서
├── validation_report.json     # 스키마·중복·분포·결측률·원본 일치성 검증 보고서
├── README.md                  # 실행 방법, 알고리즘 설명, 출처 및 한계
├── DATA_DICTIONARY.md         # 전체 필드 정의, 자료형, 원본/파생 구분
├── requirements.txt           # 파이썬 의존성 목록
└── src/
    ├── build_candidates.py    # 작업 1: 정형 JSON 기반 21,015종 후보군 구축
    ├── balanced_sampler.py    # 작업 2: OR-Tools CP-SAT 다변량 균형 표본 추출
    ├── scrape_details.py      # 작업 3-1: 최종 100개 상세 HTML 크롤링 및 원본 추출
    ├── normalize_dataset.py   # 작업 3-2: 스키마 정규화, CSV 및 샘플 생성
    └── validate_dataset.py    # 작업 4: JSON Schema·원본 정합성·분포·결측률 검증
```

## 2. 데이터 수집 전략 및 정책 준수

1. **robots.txt 사전 확인**: `https://orca-games.net/robots.txt`는 `/wp-admin/`만 차단하며 `/livly/` 공개 페이지 및 정형 데이터 접근을 허용한다.
2. **효율적 2단계 수집**: `app.js` 구조 분석 결과, 사이트가 공개 정형 JSON(`data/meta.json`, `data/index.json`, 카테고리별 `data/detail/{category}.json`)을 제공함을 확인했다. 이에 따라 전체 21,338종의 상세 HTML을 크롤링하는 비효율을 피하고, 열매(`Fruit`)를 제외한 41개 정형 JSON만으로 21,015종 후보군을 구축한 뒤 **최종 선정된 100개 아이템의 상세 HTML만** 요청 간격(0.35초) 및 로컬 캐싱을 적용해 수집했다.
3. **안전 장치**: `403`/`429` 등 접근 제한 응답 시 우회 없이 즉시 중단하며, 원본 이미지 파일은 URL만 기록하고 재배포하지 않는다.

## 3. 다변량 균형 표본 추출 알고리즘

- **모형**: OR-Tools CP-SAT 이진 정수계획법(Binary Integer Programming)
- **결정변수**: 후보 $i \in \{1, \dots, 21015\}$에 대해 $x_i \in \{0, 1\}$, 필수 제약 $\sum_i x_i = 100$
- **목적함수**: 목표 분포와 실제 분포 간 가중 L1 편차($\sum_g w_g \cdot |S_g - T_g|$) 최소화
  - 희귀도 × 위시 구간 ($w=10$), 희귀도 × 획득 경로 ($w=10$), 위시 구간 × 획득 경로 ($w=8$)
  - 판매 상태 ($w=5$), 8개 표준 카테고리 ($w=5$), 위시 카운트 변동 추세 ($w=3$)
  - 개별 가챠 중복 방지 ($w=2$, 명명 가챠당 최대 2개 제약 + 1개 초과 페널티), 세부 획득처 다양성 ($w=2$), 출시 연도 다양성 ($w=1$)
- **재현성**: `item_id` 오름차순 정렬 + `num_search_workers = 1` + `random_seed = 42`로 동일 입력 시 비트 단위로 동일한 전역 최적해(`OPTIMAL`)를 재현한다.
- **최적화 결과**: 핵심 7대 기준(희귀도×위시, 희귀도×경로, 위시×경로, 판매 상태, 8개 카테고리, 위시 변동 추세, 한정 판매 세부분류) 모두 **L1 편차 0** 달성, 명명 가챠 40종 전수 비중복.

## 4. 전체 파이프라인 실행 방법

```bash
pip install -r requirements.txt

# 1. 후보군 구축 (meta.json, index.json, detail/*.json 캐싱 수집)
python3 src/build_candidates.py

# 2. OR-Tools CP-SAT 균형 표본 100개 선정
python3 src/balanced_sampler.py

# 3. 선정된 100개 상세 HTML 수집 및 원본 추출
python3 src/scrape_details.py

# 4. 정규화 (items.json, items.csv, sample_items.json 생성)
python3 src/normalize_dataset.py

# 5. 최종 검증 (validation_report.json 생성)
python3 src/validate_dataset.py
```

## 5. 데이터 출처의 한계 및 유의사항

- **단일 출처 원칙**: Orca Games 도감 외의 마이샵 시세나 외부 DB는 일절 사용하지 않았다.
- **미제공 필드 (`null` 처리)**: 최초 획득 비용(`initial_cost`), 재화 종류(`currency_type`), 구매 제한(`purchase_limit`), 복각 가능 여부(`revival_possible`), 과거 복각 기록(`revival_history`), 교환 가능 여부(`tradeable`)는 Orca Games에 기재되지 않아 임의 생성 없이 `null`로 보존했다.
- **원본 OCR 오타 보존**: Orca Games는 앱 화면 OCR 기반으로 구축된 비공식 팬 도감으로, 일부 아이템명·가챠명에 OCR 오타가 존재한다. 원본 일치성을 위해 `name_ja` 등 원본 필드는 그대로 보존하고 `notes`에 특이사항을 기록했다.
- **한국어 명칭**: `name_ko`는 일본어 원본을 번역한 명칭이며, 공식 한국어명과 혼동되지 않도록 `name_ko_source: "translated"`를 명시했다.
