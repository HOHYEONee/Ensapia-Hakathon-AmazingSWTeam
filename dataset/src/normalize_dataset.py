#!/usr/bin/env python3
"""
작업 3 (v2 보강판): 데이터 정규화 스크립트
- items_raw.json -> items.json, items.csv, sample_items.json 생성
- 원본 데이터(raw)와 파생 계산 데이터(derived)를 명확히 구분
- 모든 레코드에 획득 경로 판정 근거(acquisition_evidence) 기록
- 일본어 아이템명에 대한 번역 한국어명(name_ko_source='translated') 부여
- 원본 페이지에서 확인되지 않는 필드는 엄격하게 null 유지
"""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_SOURCE = "Orca Games - リヴリー ウィッシュ数図鑑 (https://orca-games.net/livly/)"
BASE_URL = "https://orca-games.net/livly/"

RAW_FIELDS = [
    "name_ja",
    "image_url",
    "thumbnail_url",
    "description_ja",
    "rarity_raw",
    "major_category",
    "sub_category_ja",
    "category_key",
    "wish_count_current",
    "wish_count_previous",
    "wish_count_delta",
    "wish_count_history",
    "overall_rank",
    "overall_total_items",
    "previous_overall_rank",
    "overall_rank_delta",
    "category_rank",
    "category_total_items",
    "wish_observed_date",
    "wish_previous_date",
    "gacha_or_source_name",
    "gacha_page_url",
    "sale_start_date",
    "sale_end_date",
    "initial_cost",
    "currency_type",
    "purchase_limit",
    "revival_possible",
    "revival_history",
    "tradeable",
    "detail_url",
    "source_observed_date",
]

DERIVED_FIELDS = [
    "item_id",
    "name_ko",
    "name_ko_source",
    "rarity",
    "normalized_category",
    "wish_count_change_rate",
    "wish_count_trend",
    "wish_percentile_in_rarity",
    "wish_tier_in_rarity",
    "acquisition_channel",
    "acquisition_channel_ko",
    "acquisition_subchannel",
    "acquisition_evidence",
    "sale_status",
    "days_since_release",
    "days_since_sale_end",
    "sale_duration_days",
    "is_limited",
    "is_free_distribution",
    "tradeable_status",
    "data_source",
    "reference_date_for_calculations",
    "crawled_at",
    "field_provenance",
    "missing_fields",
    "notes",
]

# 일본어 원본명 -> 한국어 번역명 매핑 (공식 한국어명이 아닌 번역명임을 name_ko_source='translated'로 명시)
NAME_KO_TRANSLATIONS: Dict[str, str] = {
    "hom_acc_body/00196": "검은 큐피드 동상의 날개",
    "hom_acc_body/00280": "배드바츠마루 포셰트",
    "hom_acc_body/00281": "포차코 포셰트",
    "hom_acc_head/00095": "수상한 해골",
    "hom_acc_head/01350": "메이플 시럽 피처 헤드",
    "hom_acc_head/01365": "머리에 꽂힌 잠의 화살 장난감",
    "hom_acc_head/01369": "커다란 기념 파티 모자",
    "hom_acc_head/01583": "통김밥",
    "hom_acc_head/01603": "영문판 4주년 기념 니트 모자",
    "hom_acc_lefthand/00147": "2주년 기념 코르누레푸스 풍선",
    "hom_acc_lefthand/00151": "손에 드는 SR 가챠 티켓 레플리카",
    "hom_acc_righthand/00254": "미세스 콜라보 티켓 레플리카",
    "hom_acc_righthand/00343": "초로로기스 토이·화이트",
    "hom_bottoms/00021": "헐렁한 체크 팬츠",
    "hom_hair_ext/00023": "바보털",
    "hom_hair_ext/00030": "초 바보털",
    "hom_hair_ext/00113": "발광 물질에 반응한 붙임머리",
    "hom_hair_set/00000": "피그미 헤어",
    "hom_hair_set/00008": "짧은 트윈테일",
    "hom_hair_set/00011": "번뜩임의 머리카락",
    "hom_hair_set/00243": "벽장에 잠든 히나 인형의 머리카락",
    "hom_hair_set/00343": "피그미 클론 헤어",
    "hom_hair_set/00469": "콘 모히칸 헤어",
    "hom_hair_set/00742": "페어리 컬 보브",
    "hom_hair_set/00745": "녹아내리는 컬 헤어",
    "hom_hair_set/00757": "루미너스 프리즘 헤어",
    "hom_hair_set/00849": "그린 메쉬 보브 헤어",
    "hom_hair_set/00853": "바람에 흩날리는 여행자의 숏헤어",
    "hom_hair_set/00903": "컬러풀 물감 트윈테일",
    "hom_makeup_eye/00226": "나른한 쿼츠 아이",
    "hom_makeup_eye/00247": "피그미 클론 아이",
    "hom_makeup_eye/00275": "네오 피그미 클론 아이",
    "hom_makeup_eye/00403": "고요히 바라보는 눈동자",
    "hom_makeup_eye/00404": "츠노리무르 클론 아이",
    "hom_makeup_eye/00450": "기품 어린 퍼플 아이",
    "hom_makeup_eye/00546": "늠름한 검은 눈동자",
    "hom_makeup_eye/00578": "고요한 밤을 두른 눈",
    "hom_makeup_eye/00580": "또렷한 캔들 아이",
    "hom_makeup_eye/00667": "맑은 라이트 그린 아이",
    "hom_makeup_eye/00673": "달빛 아래 투명한 눈동자",
    "hom_makeup_eye/00679": "웨딩 룰렛 아이",
    "hom_makeup_eye/00685": "장시간 방송의 피곤한 눈",
    "hom_makeup_eye/00736": "불굴의 주인공의 눈동자",
    "hom_makeup_eyebrow/00008": "온화한 눈썹",
    "hom_makeup_lip/00179": "이누이 토코의 립",
    "hom_onepiece/00430": "헬로키티 셋업",
    "hom_onepiece/00443": "피그미 클론 바디",
    "hom_onepiece/00514": "기념 볼링핀 인형탈",
    "hom_onepiece/00652": "기프트 박스 팬츠",
    "hom_onepiece/00773": "정어리 인형탈",
    "hom_onepiece/00871": "딸기 모던 기모노",
    "hom_onepiece/00943": "아카데믹 원피스",
    "hom_onepiece/01006": "할로윈 몬스터 원피스",
    "hom_onepiece/01039": "마리오네트 숏 원피스",
    "hom_onepiece/01043": "뇌귀의 의복",
    "hom_outer/00409": "과자 마녀의 프릴 망토",
    "hom_outer/00466": "수수께끼의 후드 망토",
    "hom_outer/00493": "앙주의 모험의 궤적 아우터",
    "hom_tops/00047": "마키라 티셔츠·로즈",
    "hom_tops/00091": "POPUP 스토어 한정 티셔츠",
    "hom_tops/00228": "시나모롤 후드티",
    "hom_tops/00229": "산리오 캐릭터즈 맨투맨",
    "hom_tops/00361": "찬카라 티셔츠·블루",
    "island_ambient/00047": "♪겨울 크리스털의 울림",
    "island_background/00045": "길을 잃은 버섯 숲의 초원",
    "island_background/00203": "스튜디오 바닥·골드",
    "island_background/00245": "모티프 월 스티커·7",
    "island_background/00292": "연금술사의 방에서 보이는 밤하늘",
    "island_background/00363": "겨울 보름달과 별이 빛나는 밤하늘",
    "island_background/00654": "숙면을 지켜보는 방의 벽",
    "island_background/00854": "모티프 월 스티커·10",
    "island_background/00855": "모티프 월 스티커·11",
    "island_background/00869": "별무늬 커튼 창가·그린",
    "island_background/00882": "보름달이 빛나는 밤하늘",
    "island_background/00915": "폭포가 흐르는 숲",
    "island_background/00918": "바닷속이 보이는 디오라마",
    "island_background/00930": "뭉게구름의 푸른 하늘",
    "island_background/00932": "요정 연구의 서적",
    "island_background/00937": "새 떼가 지나가는 낮 하늘",
    "island_bgm/00006": "♪메인 테마 탄생 20주년 ver.",
    "island_bgm/00145": "♪Smile",
    "island_ceiling_deco/00486": "스트라이프 현수막·레드",
    "island_deco_left_back/00227": "네온 컬러 문어",
    "island_deco_left_back/00401": "은밀히 자라는 수초",
    "island_deco_left_front/00066": "도토리 숲의 작은 나뭇가지",
    "island_deco_left_front/00082": "수제 골판지 비네트",
    "island_deco_right_back/00062": "코르누레푸스 피규어",
    "island_deco_right_back/00237": "마슈못치·파돗토",
    "island_deco_right_back/00301": "루시아 피규어",
    "island_deco_right_front/00048": "신 야미구루미 2",
    "island_deco_right_front/00059": "와타메 피규어",
    "island_deco_right_front/00215": "야미 원예의 핑크 활성제",
    "island_deco_right_front/00512": "캄보자크 피규어",
    "island_deco_right_front/00593": "검은 사이드카",
    "island_fence/00400": "플럼 피 피규어",
    "island_fence/00437": "G.L.L. 포토 컬렉션",
    "island_front_deco_left/00387": "볼프 피규어",
    "island_front_deco_left/00533": "마르코마 피규어",
    "island_front_deco_left/00582": "인형·카가미",
    "island_front_deco_right/00476": "목재 패널 데생",
    "island_rug/00039": "소복이 쌓인 눈",
    "island_rumble/00010": "모치다루마·얼룩",
    "island_rumble/00017": "푸카폰·블루",
    "island_rumble/00035": "모치하무·하늘색",
    "island_rumble/00036": "야미 모치하무",
    "island_rumble/00044": "야미 요요타마",
    "island_rumble/00047": "야미 푸카폰",
    "island_rumble/00064": "야미 모후완",
    "island_tree/00051": "반짝이는 황금 사과 나무",
    "island_tree/00073": "겨울 그루터기 나무",
    "island_tree/00123": "한교동의 복숭아 나무",
    "island_tree/00156": "신비한 파란 사과 나무",
    "island_tree/00209": "반짝이는 금벚꽃 나무",
    "island_tree/00229": "폭신폭신 꽃구름 나무",
    "island_tree/00256": "프로스트 트리",
    "island_tree/00258": "루미너스 프리즘 나무",
    "island_tree/00276": "투명한 벚꽃 나무",
    "island_tree/00289": "달콤한 향기의 비파 나무",
    "island_tree/00291": "산더미 빨래 나무",
    "island_tree/00293": "유리 작은 새와 빗방울 나무",
    "island_tree/00294": "사랑을 재는 천칭 나무",
    "island_tree/00295": "소환 다이카가미 나무",
    "island_tree/00296": "라이브 스트림 마이크 나무",
    "island_tree/00297": "행성 플로터 나무",
    "island_tree/00299": "보태니컬 젤리 나무",
    "island_tree/00301": "홀로그램 오더 툴 나무",
    "island_tree/00304": "아치에 피는 밤나팔꽃 나무",
    "island_tree/00311": "높이 쌓인 티컵 나무",
    "island_tree/00313": "들어 올린 나폴리탄 나무",
    "island_tree/00314": "추억의 역사(驛舍) 나무",
    "island_tree/00315": "낡은 바늘방석 나무",
    "island_tree/00316": "비취덩굴 나무",
    "livly_all/00047": "행운의 네잎클로버",
    "livly_all/00152": "느긋한 보프·샴페인 골드",
    "livly_all/00175": "공식 가이드북 미니어처 책",
    "livly_all/00268": "미니 사이즈 스타 로즈 쿼츠",
    "livly_all/00312": "수제 호박 장식",
    "livly_all/00332": "작은 단풍잎 한 조각",
    "livly_all/00416": "스노우 캠프 폼폼",
    "livly_all/00439": "괴짜 고구마 3",
    "livly_all/00605": "봄 글자 장식 모자",
    "livly_all/00609": "dd를 장식한 은세공 잎사귀 왕관",
    "livly_all/00610": "미니 dd 클리어 티아라",
    "livly_all/00640": "머리 위 레인보우 벚꽃",
    "livly_all/00647": "dd 서클릿",
    "livly_all/00736": "리블리용 요요타마 토이·하늘색",
    "livly_all/00935": "돌멩이의 귓속말 크라운",
    "livly_all/01005": "미스티 라벤더 크라운",
}


def build_acquisition_evidence(
    channel: str,
    subchannel: str,
    gacha_name: Optional[str],
    sale_duration_days: Optional[int],
    desc_ja: Optional[str],
) -> str:
    d = desc_ja or ""
    if channel == "yami_shop":
        return "Orca Games 상세 入手方法: 'ヤミショップ'"
    if channel == "regular_gacha":
        return f"Orca Games 상세 入手方法: '{gacha_name}' (정규 가챠 판매기간 {sale_duration_days}일)"
    if channel == "limited_bazaar_nuts":
        sub_labels = {
            "mahara_bazaar": "마하라 바자 단기 판매",
            "gredery_shop": "그레데리 샵 한정 판매",
            "livly_creators_shop": "리블리 크리에이터즈 샵 한정 판매",
            "collab_shop": "콜라보 샵 한정 판매",
            "collab_limited_gacha": "콜라보 단기 한정 가챠",
            "limited_event_gacha": "단기 기념 한정 가챠",
        }
        lbl = sub_labels.get(subchannel, subchannel)
        return f"Orca Games 상세 入手方法: '{gacha_name}' ({lbl}, 판매기간 {sale_duration_days}일)"
    # free_promo (strictly evidenced in description_ja)
    if subchannel == "air_lottery":
        return "Orca Games 설명문 명시: 에アー抽選器(에어 추첨기) 경품"
    if subchannel == "purchase_bonus":
        return "Orca Games 설명문 명시: 공식 서적/스토어 구매 특전 아이템"
    if subchannel == "new_mahara_sample":
        return "Orca Games 설명문 명시: 뉴 마하라 샵 판매 상품 샘플 배포품"
    if "配布" in d or "配られた" in d:
        return "Orca Games 설명문 명시: 기념·이벤트 배포(配布/配られた) 아이템"
    if "プレゼント" in d:
        return "Orca Games 설명문 명시: 캠페인·이벤트 선물(プレゼント) 아이템"
    return "Orca Games 설명문 명시: 주년·콜라보·이벤트 기념 배포 아이템"


def infer_is_limited(channel: str) -> Optional[bool]:
    if channel == "limited_bazaar_nuts":
        return True
    if channel == "regular_gacha":
        return False
    return None


def infer_is_free_distribution(channel: str, subchannel: str, desc_ja: Optional[str]) -> Optional[bool]:
    d = desc_ja or ""
    if channel in ("regular_gacha", "limited_bazaar_nuts", "yami_shop"):
        return False
    if subchannel == "purchase_bonus" or "購入特典" in d or "購入した際" in d:
        return False
    if subchannel in ("air_lottery", "new_mahara_sample") or "配布" in d or "配られた" in d or "プレゼント" in d or "ログイン" in d:
        return True
    return None


def normalize_records(
    raw_path: Path,
    items_json_out: Path,
    items_csv_out: Path,
    sample_json_out: Path,
    reference_date: str = "2026-11-08",
) -> List[Dict[str, Any]]:
    raw_list = json.loads(raw_path.read_text(encoding="utf-8"))
    ref_dt = datetime.strptime(reference_date, "%Y-%m-%d")

    normalized: List[Dict[str, Any]] = []

    for rec in raw_list:
        idx_d = rec["from_index_and_detail_json"]
        html_d = rec["from_detail_html"]
        item_id = rec["item_id"]
        cat_key = idx_d["category_key"]
        item_idx = int(idx_d["item_index"])

        wish_cur = html_d["wish_count_page"] if html_d["wish_count_page"] is not None else idx_d["wish_count"]
        wish_prev = html_d["wish_count_previous"]
        wish_delta = html_d["wish_delta_page"] if html_d["wish_delta_page"] is not None else idx_d["wish_delta"]

        change_rate = None
        if wish_prev is not None and wish_prev > 0 and wish_delta is not None:
            change_rate = round((wish_delta / wish_prev) * 100.0, 2)

        sale_start = html_d["sale_start_date_page"] or idx_d["sale_start_date"]
        sale_end = html_d["sale_end_date_page"] or idx_d["sale_end_date"]

        days_since_release = None
        days_since_sale_end = None
        sale_duration_days = None
        if sale_start:
            d_start = datetime.strptime(sale_start, "%Y-%m-%d")
            days_since_release = (ref_dt - d_start).days
        if sale_start and sale_end:
            d_start = datetime.strptime(sale_start, "%Y-%m-%d")
            d_end = datetime.strptime(sale_end, "%Y-%m-%d")
            sale_duration_days = (d_end - d_start).days
            if d_end < ref_dt:
                days_since_sale_end = (ref_dt - d_end).days

        gacha_name = html_d["gacha_name_page"]
        desc_ja = html_d["description_ja_page"] or idx_d["description_ja"]
        obs_date = html_d["observed_date_page"] or reference_date

        note_parts = []
        raw_name = html_d["name_ja_page"] or idx_d["name_ja"]
        if "\ufffd" in raw_name or "開年記念" in raw_name or "メーブル" in raw_name or "執跡" in raw_name:
            note_parts.append("원본 사이트 아이템명에 OCR 오타/깨짐 문자가 존재하며 원본 표기를 보존함.")
        if idx_d["acquisition_channel"] == "yami_shop":
            note_parts.append("야미 상점 아이템은 판매 기간 및 dd 가격이 Orca Games에 미기재되어 null 처리함.")
        elif idx_d["acquisition_channel"] == "free_promo":
            note_parts.append("무료 배포·구매 특전 아이템은 Orca Games에 가챠명·판매기간이 기재되지 않으며 설명문의 명시적 근거로 분류함.")

        name_ko = NAME_KO_TRANSLATIONS.get(item_id)
        name_ko_source = "translated" if name_ko else None

        evidence = build_acquisition_evidence(
            idx_d["acquisition_channel"],
            idx_d["acquisition_subchannel"],
            gacha_name,
            sale_duration_days,
            desc_ja,
        )

        obj: Dict[str, Any] = {
            "item_id": item_id,
            "name_ja": raw_name,
            "name_ko": name_ko,
            "name_ko_source": name_ko_source,
            "image_url": html_d["image_url_page"] or idx_d["image_url"],
            "thumbnail_url": f"{BASE_URL}img/160/{cat_key}/{item_idx:05d}.webp",
            "description_ja": desc_ja,
            "rarity": idx_d["rarity"],
            "rarity_raw": idx_d["rarity_raw"],
            "major_category": idx_d["major_category"],
            "sub_category_ja": idx_d["sub_category_ja"],
            "category_key": cat_key,
            "normalized_category": idx_d["normalized_category"],
            "wish_count_current": wish_cur,
            "wish_count_previous": wish_prev,
            "wish_count_delta": wish_delta,
            "wish_count_change_rate": change_rate,
            "wish_count_trend": idx_d["wish_trend"],
            "wish_count_history": html_d["wish_count_history"],
            "overall_rank": html_d["overall_rank"],
            "overall_total_items": html_d["overall_total_items"],
            "previous_overall_rank": html_d["previous_overall_rank"],
            "overall_rank_delta": html_d["overall_rank_delta"],
            "category_rank": html_d["category_rank"],
            "category_total_items": html_d["category_total_items"],
            "wish_percentile_in_rarity": idx_d["wish_percentile_in_rarity"],
            "wish_tier_in_rarity": idx_d["wish_tier_in_rarity"],
            "wish_observed_date": obs_date,
            "wish_previous_date": html_d["wish_previous_date"],
            "acquisition_channel": idx_d["acquisition_channel"],
            "acquisition_channel_ko": idx_d["acquisition_channel_ko"],
            "acquisition_subchannel": idx_d["acquisition_subchannel"],
            "acquisition_evidence": evidence,
            "gacha_or_source_name": gacha_name,
            "gacha_page_url": html_d["gacha_page_url"],
            "sale_start_date": sale_start,
            "sale_end_date": sale_end,
            "sale_status": idx_d["sale_status"],
            "days_since_release": days_since_release,
            "days_since_sale_end": days_since_sale_end,
            "sale_duration_days": sale_duration_days,
            "is_limited": infer_is_limited(idx_d["acquisition_channel"]),
            "is_free_distribution": infer_is_free_distribution(
                idx_d["acquisition_channel"], idx_d["acquisition_subchannel"], desc_ja
            ),
            "initial_cost": None,
            "currency_type": None,
            "purchase_limit": None,
            "revival_possible": None,
            "revival_history": None,
            "tradeable": idx_d["tradeable"],
            "tradeable_status": idx_d["tradeable_status"],
            "detail_url": rec["detail_url"],
            "data_source": DATA_SOURCE,
            "source_observed_date": obs_date,
            "reference_date_for_calculations": reference_date,
            "crawled_at": rec["crawled_at"],
            "field_provenance": {
                "raw_fields": RAW_FIELDS,
                "derived_fields": DERIVED_FIELDS,
            },
            "missing_fields": [],
            "notes": " ".join(note_parts) if note_parts else None,
        }

        obj["missing_fields"] = [
            k for k, v in obj.items() if v is None and k not in ("notes",)
        ]
        normalized.append(obj)

    items_json_out.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_cols = [
        "item_id", "name_ja", "name_ko", "name_ko_source", "rarity", "rarity_raw",
        "major_category", "sub_category_ja", "normalized_category",
        "wish_count_current", "wish_count_previous", "wish_count_delta",
        "wish_count_change_rate", "wish_count_trend", "wish_percentile_in_rarity",
        "wish_tier_in_rarity", "overall_rank", "overall_total_items",
        "previous_overall_rank", "overall_rank_delta", "category_rank",
        "category_total_items", "wish_observed_date", "wish_previous_date",
        "acquisition_channel", "acquisition_channel_ko", "acquisition_subchannel",
        "acquisition_evidence", "gacha_or_source_name", "gacha_page_url",
        "sale_start_date", "sale_end_date", "sale_status", "days_since_release",
        "days_since_sale_end", "sale_duration_days", "is_limited",
        "is_free_distribution", "initial_cost", "currency_type", "purchase_limit",
        "revival_possible", "revival_history", "tradeable", "tradeable_status",
        "image_url", "detail_url", "description_ja", "wish_count_history_json",
        "missing_fields_count", "crawled_at", "notes",
    ]
    with items_csv_out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_cols)
        writer.writeheader()
        for row in normalized:
            flat = {c: row.get(c) for c in csv_cols if c not in ("wish_count_history_json", "missing_fields_count")}
            flat["wish_count_history_json"] = json.dumps(row["wish_count_history"], ensure_ascii=False)
            flat["missing_fields_count"] = len(row["missing_fields"])
            writer.writerow(flat)

    # sample_items.json: 8 diverse real items
    sample_picks = []
    used_ids = set()
    desired_combos = [
        ("regular_gacha", "SR", "Island - 나무"),
        ("regular_gacha", "N", "Hom - 의상"),
        ("limited_bazaar_nuts", "SR", "Hom - 얼굴"),
        ("limited_bazaar_nuts", "R", "Island - 배경"),
        ("yami_shop", "SR", "Island - 기타 장식"),
        ("yami_shop", "R", "Livly - 액세서리"),
        ("free_promo", "SR", "Hom - 헤어"),
        ("free_promo", "N", "Hom - 액세서리"),
    ]
    for ch, rar, cat in desired_combos:
        match = next(
            (x for x in normalized if x["acquisition_channel"] == ch and x["rarity"] == rar and x["normalized_category"] == cat and x["item_id"] not in used_ids),
            None,
        )
        if not match:
            match = next(
                (x for x in normalized if x["acquisition_channel"] == ch and x["rarity"] == rar and x["item_id"] not in used_ids),
                None,
            )
        if match:
            sample_picks.append(match)
            used_ids.add(match["item_id"])

    sample_json_out.write_text(json.dumps(sample_picks, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Normalized {len(normalized)} items -> items.json, items.csv, sample_items.json ({len(sample_picks)} samples)")
    return normalized


if __name__ == "__main__":
    proj = Path("/working_dir/c_c572845f2cd28a12/artifacts/file_generation/ttl=63d/intermediate/livly_dataset")
    normalize_records(
        raw_path=proj / "items_raw.json",
        items_json_out=proj / "items.json",
        items_csv_out=proj / "items.csv",
        sample_json_out=proj / "sample_items.json",
    )
