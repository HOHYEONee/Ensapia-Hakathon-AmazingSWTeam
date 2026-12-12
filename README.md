# Ensapia-Hakathon-AmazingSWTeam

Ensapia 가천대학교 해커톤에서 [위대한숲웨팟]으로 참여

- 행사: ENSAPIA AI 해커톤 (가천대학교 Enterprise AI Challenge)
- 트랙 · 과제: 개발 트랙 · 과제 01 (기존 아바타 서비스에 AI 기능 더하기)
- 대상 서비스: 리블리 아일랜드

## 프로젝트: 리블리 아일랜드 AI 교환 도우미

신규 이용자가 교환 제안을 받았을 때, 교환의 재미는 그대로 두고 **판단에 필요한 근거만** 보여 주는 도우미입니다. 성사 확률이나 점수를 내지 않고, 공식 조건 · 상대 마이룰 · 아이템 관측값 · 커뮤니티 관점을 출처와 함께 설명합니다.

## 저장소 구성

| 폴더 | 내용 |
|---|---|
| [`dataset/`](dataset/) | Orca Games 공개 데이터에서 균형 표본 추출한 실제 아이템 100종과 수집·검증 파이프라인 |
| [`engine/`](engine/) | 교환 분석 엔진 (Python 표준 라이브러리, JSON HTTP API, 테스트·평가 데이터). 자세한 내용은 [`engine/README.md`](engine/README.md) |
| [`scenarios/`](scenarios/) | 페르소나 평가용 교환 시나리오: 정상 300건(Pilot 20건 포함), 예외 60건, 생성기·보고서·테스트. 레이블 없음. 자세한 내용은 [`scenarios/README.md`](scenarios/README.md) |

엔진의 기본 카탈로그 `engine/data/orca_items.json`은 `dataset/items.json`(v2)에서 변환한 것입니다. `engine/exchange_engine/catalog.py`의 `from_dataset_v2`가 v2 형식을 그대로 읽을 수도 있습니다.

## 빠르게 실행하기

Python 3.11 이상이 필요합니다.

```sh
cd engine
python3 -m unittest discover -s tests -v
python3 -m exchange_engine.evaluate
python3 -m exchange_engine.server --port 8000
curl -sS http://127.0.0.1:8000/v1/analyze -H 'Content-Type: application/json' --data-binary @examples/real_trade.json
```

## 데이터 출처와 한계

- 아이템 메타데이터: [Orca Games - リヴリー ウィッシュ数図鑑](https://orca-games.net/livly/) 공개 페이지. 위시 수 관측일 2026-11-08. 이미지는 URL만 기록하고 재배포하지 않습니다.
- 공식 교환 조건: [리블리 아일랜드 공식 도움말](https://livly.zendesk.com/hc/en-us/articles/5080628022681-How-do-I-trade)
- 커뮤니티 관점: 위키 · note · Reddit · Yahoo 지식 공개 글의 요약과 링크 (`engine/data/knowledge.json`)
- 교환 가능 여부, 가격, 복각 이력은 공개 출처에 없어 비워 두었습니다(`null`). 엔진은 이 값을 추측하지 않고 "게임에서 확인"으로 안내합니다.
- 프로필 · 평가 케이스의 일부는 테스트용 합성 데이터이며 JSON에 `synthetic`으로 표시돼 있습니다.

이 저장소는 해커톤 시연용 프로토타입이며, 공식 서비스와 연동되지 않습니다.
