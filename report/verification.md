# 보고서 수치 검증표

대상 문서: `위대한숲웨팟_리블리_교환도우미_소개.pdf` (원본 `위대한숲웨팟_리블리_교환도우미_소개.html`)
확인일: 2026-12-13. 저장소 기준: main 62445d3. 작업 시점의 main은 68ca681이며, 아래에서 62445d3과 값이 달라진 항목은 따로 적었다.

상태 표기: 확인(저장소 파일에서 다시 계산하거나 읽음), 웹 확인(출처 페이지를 열어 확인), 제공(작성 지시로 받은 내용이며 저장소에서 확인하지 못함), 미확인(출처를 열지 못함).

## 1장, 2장

| 문서의 내용 | 값 | 근거 | 상태 |
| --- | --- | --- | --- |
| 아치에 피는 밤나팔꽃 나무 | island_tree/00304, SR, 위시 7,522, 판매 중 | dataset/items.json (sale_status on_sale), Orca Games 상세 페이지 (판매 기간 2026-08-01~2027-01-29) | 확인, 웹 확인 |
| 폭신폭신 꽃구름 나무 | island_tree/00229, SR, 위시 24,161, 판매 종료 | dataset/items.json (sale_status ended_under_1y), Orca Games 상세 페이지 (판매 기간 2025-07-01~2025-12-29) | 확인, 웹 확인 |
| 위시 수 차이 | 약 3.21배 (24,161 / 7,522 = 3.212) | 계산 | 확인 |
| 위시 수 관측일 | 2026-11-08 | dataset/items.json wish_observed_date (100종 모두), Orca Games 조사일 | 확인, 웹 확인 |
| 서로의 위시리스트 설정 | 가상 프로필 | backend/demo_profiles.json (demo-me 위시에 00229, demo-u01 위시에 00304) | 확인 |
| 상대 마이룰 원문 | 같은 레어도끼리 교환해요! / 위시템 우선이에요~ | backend/demo_profiles.json demo-u01 | 확인 |
| SR 나무 15종, 105쌍, 두 배 이상 차이 50쌍 | 15, 105, 50 | dataset/items.json에서 rarity SR, category_key island_tree 조합을 다시 계산 | 확인 |
| 공식 교환 조건 7가지 | 호무 레벨 10, 친구, 인계 ID, 중복 보유, 30GP, 최대 8개, 24시간 | contracts/eligibility.md (팀이 2026-12-11 공식 도움말에서 확인했다고 기록). 그림 4와 그림 5에서 친구 조건, 배송비 30, 자동 취소 남은 시간을 직접 확인 | 확인 (공식 도움말 페이지 자체는 403으로 열지 못함) |
| 그림 4의 위시 수와 판매 기간 | 5685, 2026.12.01~2027.05.31 | 올려 준 사진 image12.jpg | 확인 |
| 그림 5의 배송비와 남은 시간 | 30, 23시간 | 올려 준 사진 file3.png | 확인 |
| 그림 3의 게시글 문구 | 중복템 <-> 위시템 교환 받아요! 외 | 올려 준 사진 image10.jpg | 확인 |
| 커뮤니티 가이드: 레어도와 위시 수를 맞춘다, 판매 종료품은 1.5~2배로 본다, 신경 쓰지 않는 사람도 있다 | 원문 인용 확인 | note.com/volurk/n/nb49de8f2ba61 | 웹 확인 |
| 커뮤니티 위시 수 논의 (atwiki) | 링크만 수록 | w.atwiki.jp/newlivlyisland/pages/42.html | 미확인 (403). 본문 주장은 Volurk 글에서 확인된 범위로만 썼다 |
| 입문자 공개 질문 | 2026-09-11 게시, 과거 배포품과 판매 중 아이템 교환이 적절한지 질문 | Yahoo! 지혜주머니 q13331266873 | 웹 확인 |
| きままに交換 | 2026년 12월 중 도입 예정, 친구가 아닌 이용자와 교환, 조건은 同一レアリティのみ와 自分が未所持のアイテムのみ | livly-guide.com (2026-12-01 글), livly-lib.com (2026-11-30 글) | 웹 확인. 두 글 모두 도입 예정이라고 적으며 실제 출시 여부는 확인하지 못함 |

## 3장

| 문서의 내용 | 근거 | 상태 |
| --- | --- | --- |
| 디지털 온토스, 아바타로 성별과 나이 같은 제약에서 벗어나 자기답게 존재 | ensapia.com/business/ (일본어 원문 デジタル・オントス) | 웹 확인 |
| Empowering everyone to invent themselves in our boundless world. | ensapia-tokyo.com/en/about_us/our_pathway/ Philosophy | 웹 확인 |
| Put yourself in someone else's shoes | 같은 페이지 Employee Ethos | 웹 확인 |
| 함께 보낸 시간이 쌓이는 공간이라는 표현 | 열어 본 페이지에서 확인하지 못해 본문에서 뺐다 | 제외 |

## 4장

| 문서의 내용 | 근거 | 상태 |
| --- | --- | --- |
| 그림 1, 6~10의 화면 문구와 대사 | qa/ux-redesign/screenshots/desktop_02~07 화면 그대로 인용 | 확인 |
| 웨딩 룰렛 아이 R, 비취덩굴 나무 SR | dataset/items.json hom_makeup_eye/00679, island_tree/00316 | 확인 |
| 새싹집사 호무 레벨 8 | backend/demo_profiles.json demo-u08, 그림 8 | 확인 |
| 명시적 응답만 가중치 갱신, 모른다는 답과 무응답과 상대 응답은 학습에 쓰지 않음 | README.md 주요 기능 표 | 확인 |
| 두 화면이 같은 분석을 읽고 자동 테스트가 일치를 확인 | README.md 화면 구성 | 확인 |
| 그림 11은 필수 마이룰 위반 별도 사례, 적합도 0 고정 | qa/ux-redesign/screenshots/desktop_12_tech_model.png | 확인 |

## 5장, 6장

| 문서의 내용 | 값 | 근거 | 상태 |
| --- | --- | --- | --- |
| 실행 중 외부 언어 모델 호출 | 0회 | README.md | 확인 |
| 모델 파일 크기 | 22 KB (22,518바이트) | models/model_v2_interaction.joblib | 확인 |
| 여덟 성향 이름 | 희귀도 우선형 외 7종 | qa/ux-redesign/screenshots/desktop_12_tech_model.png | 확인 |
| 아이템 | 100종, N 33, R 33, SR 34, 획득 경로 4종 각 25 | dataset/items.json 재집계 | 확인 |
| 제안 | 300건, 270개 그룹 (구성원 1개 그룹 240, 2개 그룹 30), 예외 60건 | scenarios/scenarios.jsonl 재집계, scenarios/scenario_report.json | 확인 |
| 위시리스트 상태 | 일치 77, 불일치 77, 미확인 77, 부분 일치 69 | scenarios/scenario_report.json wishlist_state 300 | 확인 |
| 마이룰 상태 | 위반 76, 불명 75, 없음 75, 충족 74 | scenarios/scenario_report.json rule_status 300 | 확인 |
| 합성 판단 | 2,400건, 수락 1,309, 거절 1,008, 유보 83 | README.md, FINAL_REPORT.md (레이블 원본은 저장소에 없음) | 확인 (집계 문서 기준) |
| 판단 모델 | Claude Opus 5.5, 제안마다 한 번의 요청 | README.md, agents/README.md | 확인 |
| 특징 | 112개 중 상수 20개 제거, 92개 사용 | README.md, ml/EVALUATION.md | 확인 |

## 7장

| 문서의 내용 | 값 | 근거 | 상태 |
| --- | --- | --- | --- |
| 대회 제공 Claude Code 계정(Claude Fable)으로 개발 | | 작성 지시 | 제공 |
| 첫 모델: 241개 제안 모두 희귀도 우선형이 최고 | P1 241, 나머지 0 | qa/final/results/ml_persona_experiment.json additive_lr most_lenient_persona_counts | 확인 |
| 변경 후 성향별 최고 횟수 | 70, 22, 49, 13, 25, 24, 34, 4 | 같은 파일 interaction_C0.1 | 확인 |
| 선택 규칙을 실행 전에 기록 | | ml/EVALUATION.md 4절, 같은 JSON의 selection.rule | 확인 |
| CatBoost | 정확도 83.14%, 유보 F1 0.075, 단일 시드 | ml/EVALUATION.md 4절 표 | 확인 |
| 결함 기록 | F-01~F-24 | QA_REPORT.md, FINAL_REPORT.md | 확인 |
| F-01 수정 확인 | 0건에서 1건, 가중치 8개 변경 | FINAL_REPORT.md 결함 표 | 확인 |
| 사수 체크인 기록 | 첨부되지 않아 쓰지 않음 | | 제외 |

## 8장, 9장

| 문서의 내용 | 값 | 근거 | 상태 |
| --- | --- | --- | --- |
| 전체 정확도 | 77.96% → 80.56% (+2.60%p) | ml/EVALUATION.md 4절 표 | 확인 |
| 소수 판단 재현율 | 32.21% → 62.32% (+30.11%p) | 같은 표 | 확인 |
| 이견이 있던 제안의 정확도 | 61.40% → 71.19% (+9.79%p) | 같은 표 | 확인 |
| Macro F1 | 71.64% → 70.46% (-1.18%p) | 같은 표 | 확인 |
| 판단 유보 F1 | 0.589 → 0.492 (-0.097) | 같은 표 | 확인 |
| 로그 손실 | 0.530 → 0.475 | 같은 표 | 확인 |
| 평가 범위 | 제안 241건, 응답 1,928건, 215개 그룹, 5분할, 시드 5개, 소수 판단 190건 | ml/EVALUATION.md 4절, ml_persona_experiment.json scope | 확인 |
| 재사용 홀드아웃 | 55개 그룹 472행, 정확도 82.84% → 84.32%, 95% 구간 -2.80~+5.48%p, 로그 손실 0.495 → 0.391 | ml/EVALUATION.md 5절 표 | 확인 |
| 개인화 | 10회 후 +0.11%p → +1.36%p, 160회 중 30회 악화 | ml/EVALUATION.md 6절 표 | 확인 |
| 정답 성향 최대 가중치 비율 | 38.8% | 같은 표 | 확인 |
| 자동 테스트 | 173건 통과 | 62445d3의 README.md | 확인. 현재 main(68ca681)의 README는 196건으로 적는다 |
| 브라우저 검사 | 30건 통과 (개편 전 화면) | README.md, FINAL_REPORT.md | 확인 |
| 시나리오 처리 | 360건, 실패 0건, 규칙 위반 항상 차단 | README.md, FINAL_REPORT.md | 확인 |
| 분석 API 응답 | 중앙값 6.6 ms, P95 7.8 ms, 200회, 로컬 서버, 개편 전 | FINAL_REPORT.md (6.60, 7.84) | 확인 |
| 유보 레이블 | 83건 | README.md | 확인 |

## 문서 형식 점검

| 항목 | 결과 |
| --- | --- |
| 쪽수와 판형 | A4 세로 16쪽, 쪽번호 있음 |
| 글꼴 | 맑은 고딕 포함, 본문 검색과 복사 가능 |
| 가운뎃점, 중간점, 긴 대시 | PDF 본문 텍스트에서 0개 (화면 사진 속 원래 문구는 고치지 않음) |
| 쓰지 않기로 한 표현 | 0개 |
| 링크 | 30개, 클릭 가능 |
| 표 잘림 | 없음 |

## 사진 출처

| 그림 | 파일 | 원본 |
| --- | --- | --- |
| 그림 1 | images/app_03_advice.png | qa/ux-redesign/screenshots/desktop_03_advice.png 일부 확대 |
| 그림 2 | images/game_01_exchange_boards.jpg | 올려 준 사진 image8.jpg |
| 그림 3 | images/game_02_board_posts.jpg | 올려 준 사진 image10.jpg, 닉네임과 아바타 가림 |
| 그림 4 | images/game_03_wish_count_friend_only.jpg | 올려 준 사진 image12.jpg |
| 그림 5 | images/game_04_request_fee_expiry.jpg | 올려 준 사진 file3.png, 닉네임과 아바타 가림 |
| 그림 6 | images/app_02_partner_profile_loaded.png | qa/ux-redesign/screenshots/desktop_02 일부 확대 |
| 그림 7 | images/app_06_required_myrule_conflict.png | qa/ux-redesign/screenshots/desktop_06 일부 확대 |
| 그림 8 | images/app_07_official_condition.png | qa/ux-redesign/screenshots/desktop_07 일부 확대 |
| 그림 9 | images/app_04_preference_question.png | qa/ux-redesign/screenshots/desktop_04 일부 확대 |
| 그림 10 | images/app_05_result_reaction.png | qa/ux-redesign/screenshots/desktop_05 일부 확대 |
| 그림 11 | images/app_12_tech_model.png | qa/ux-redesign/screenshots/desktop_12_tech_model.png |
| 그림 12 | 구성도 | HTML 도형 (편집 가능) |
| 그림 13 | images/app_00_before_redesign.png | qa/final/screenshots/01_desktop_boot.png 일부 확대 |
