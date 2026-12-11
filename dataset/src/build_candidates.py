#!/usr/bin/env python3
"""
작업 1: 리블리 아일랜드 아이템 후보군 구축 스크립트
출처: Orca Games (https://orca-games.net/livly/)

- 공개 정형 데이터(meta.json, index.json, detail/{category}.json)를 캐싱하여 수집
- 열매(Fruit) 카테고리 및 중복/교환불가 확인 아이템 제외
- 동일 희귀도 내 위시 카운트 백분위 및 구간(low/mid/high) 산출
- 획득 경로(4분류 + 세부분류), 판매 상태(공통 기준일 기반), 8개 표준 카테고리 매핑
"""

import json
import os
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import requests

BASE_URL = "https://orca-games.net/livly/"
USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
REQUEST_DELAY_SEC = 0.4

# 8개 표준 카테고리 매핑 테이블
CATEGORY_MAP = {
    "island_tree": "Island - 나무",
    "island_background": "Island - 배경",
    # Island - 기타 장식
    "island_pedestal": "Island - 기타 장식",
    "island_ground": "Island - 기타 장식",
    "island_rug": "Island - 기타 장식",
    "island_fence": "Island - 기타 장식",
    "island_deco_left_back": "Island - 기타 장식",
    "island_deco_right_back": "Island - 기타 장식",
    "island_deco_left_front": "Island - 기타 장식",
    "island_deco_right_front": "Island - 기타 장식",
    "island_front_deco_left": "Island - 기타 장식",
    "island_front_deco_right": "Island - 기타 장식",
    "island_space_color": "Island - 기타 장식",
    "island_frame": "Island - 기타 장식",
    "island_ceiling_deco": "Island - 기타 장식",
    "island_bgm": "Island - 기타 장식",
    "island_ambient": "Island - 기타 장식",
    "island_filter": "Island - 기타 장식",
    "island_rumble": "Island - 기타 장식",
    # Hom - 헤어
    "hom_hair_set": "Hom - 헤어",
    "hom_hair_ext": "Hom - 헤어",
    # Hom - 얼굴 (메이크업/얼굴 파츠)
    "hom_makeup_eye": "Hom - 얼굴",
    "hom_makeup_lip": "Hom - 얼굴",
    "hom_makeup_cheek": "Hom - 얼굴",
    "hom_makeup_eyebrow": "Hom - 얼굴",
    "hom_makeup_nose": "Hom - 얼굴",
    "hom_makeup_face": "Hom - 얼굴",
    # Hom - 의상
    "hom_onepiece": "Hom - 의상",
    "hom_tops": "Hom - 의상",
    "hom_bottoms": "Hom - 의상",
    "hom_shoes": "Hom - 의상",
    "hom_outer": "Hom - 의상",
    "hom_inner": "Hom - 의상",
    # Hom - 액세서리
    "hom_acc_head": "Hom - 액세서리",
    "hom_acc_face": "Hom - 액세서리",
    "hom_acc_righthand": "Hom - 액세서리",
    "hom_acc_lefthand": "Hom - 액세서리",
    "hom_acc_body": "Hom - 액세서리",
    "hom_acc_background": "Hom - 액세서리",
    "hom_acc_skin": "Hom - 액세서리",
    # Livly - 액세서리
    "livly_all": "Livly - 액세서리",
}

RARITY_CODE_MAP = {2: "SR", 1: "R", 0: "N"}
RARITY_RAW_MAP = {2: "SR", 1: "R", 0: "なし"}

CHANNEL_KO_MAP = {
    "regular_gacha": "일반 가챠",
    "limited_bazaar_nuts": "한정 판매·바자·너츠",
    "yami_shop": "야미 상점",
    "free_promo": "무료 배포·구매 특전",
}


def fetch_cached_json(rel_path: str, cache_path: Path, session: requests.Session) -> Any:
    if cache_path.exists():
        with cache_path.open("r", encoding="utf-8") as f:
            return json.load(f)
    time.sleep(REQUEST_DELAY_SEC)
    resp = session.get(BASE_URL + rel_path, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def classify_acquisition(
    gacha: str, desc: str, name: str, start: str, end: str, duration_days: Optional[int]
) -> tuple[str, str]:
    """
    Orca Games 원본 데이터(gacha명, 판매기간, 설명문)를 기반으로
    4개 대분류 획득 경로와 세부분류를 결정한다.
    """
    g = (gacha or "").strip()
    d = (desc or "").strip()
    n = (name or "").strip()

    # 1. 야미 상점
    if g == "ヤミショップ":
        return "yami_shop", "yami_shop"

    # 2. 가챠/상점명이 없는 경우 -> 무료 배포·구매 특전·이벤트·복권 등
    if not g:
        if "くじ" in d or "LUCKY" in d.upper():
            return "free_promo", "lucky_jumbo_lotto"
        if "抽選" in d:
            return "free_promo", "air_lottery"
        if "特典" in d or "購入" in d or "公式" in d or "アートブック" in d or "ガイドブック" in d or "ストア" in d:
            return "free_promo", "purchase_bonus"
        if "G.L.L" in d or "GLL" in d or "G.L." in n:
            return "free_promo", "gll_club"
        if "配布" in d or "プレゼント" in d or "周年" in d or "記念" in d or "イベント" in d or "コラボ" in d or "ラボ" in d:
            return "free_promo", "event_anniversary_gift"
        if "ニューマハラショップ" in d:
            return "free_promo", "new_mahara_sample"
        return "free_promo", "other_free_or_promo"

    # 3. 한정 판매·바자·너츠·그레데리·리브크리·콜라보
    if g == "グレデリーショップ":
        return "limited_bazaar_nuts", "gredery_shop"
    if "リヴクリ" in g:
        return "limited_bazaar_nuts", "livly_creators_shop"
    if "コラボショップ" in g or g.upper() == "COLLABSHOP":
        return "limited_bazaar_nuts", "collab_shop"
    # OCR 깨짐으로 기록된 마하라 매드니스/너츠/특수 한정 상점(13~27일 다회 개최)
    if "というわけではないのでしょう" in g:
        return "limited_bazaar_nuts", "mahara_madness_or_nuts"

    # 판매 기간이 60일 이하인 단기 한정 가챠/바자/콜라보
    if duration_days is not None and duration_days <= 60:
        if duration_days in (13, 14, 31) and g not in ("Livly's History",):
            return "limited_bazaar_nuts", "mahara_bazaar"
        if duration_days in (28, 29, 59):
            return "limited_bazaar_nuts", "collab_limited_gacha"
        return "limited_bazaar_nuts", "limited_event_gacha"

    # 4. 일반 가챠 (통상 약 180일 판매)
    return "regular_gacha", "mahara_regular_gacha"


def classify_sale_status(
    channel: str, start: str, end: str, ref_date: datetime
) -> tuple[str, Optional[int], Optional[int], Optional[int]]:
    """
    공통 기준일(ref_date)을 바탕으로 판매 상태 및 경과 일수 산출.
    야미 상점, 무료 배포 등 일반 판매기간 개념이 다른 항목은 non_standard_period 처리.
    """
    if not start or not end or channel in ("yami_shop", "free_promo"):
        return "non_standard_period", None, None, None

    d_start = datetime.strptime(start, "%Y-%m-%d")
    d_end = datetime.strptime(end, "%Y-%m-%d")
    duration = (d_end - d_start).days
    days_since_release = (ref_date - d_start).days

    if d_end >= ref_date:
        return "on_sale", duration, days_since_release, None

    days_since_end = (ref_date - d_end).days
    if days_since_end < 365:
        return "ended_under_1y", duration, days_since_release, days_since_end
    return "ended_over_1y", duration, days_since_release, days_since_end


def check_tradeable(desc: str) -> tuple[Optional[bool], str]:
    """
    원본 데이터에서 교환 불가 명시 문구 확인.
    명시되지 않은 경우 임의로 추정하지 않고 unknown(null)으로 표시한다.
    """
    d = desc or ""
    if "交換不可" in d or "トレード不可" in d or "プレゼント不可" in d:
        return False, "confirmed_non_tradeable"
    return None, "unknown"


def build_candidates(cache_dir: Path, output_path: Path) -> Dict[str, Any]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    meta = fetch_cached_json("data/meta.json", cache_dir / "data_meta.json", session)
    index = fetch_cached_json("data/index.json", cache_dir / "data_index.json", session)

    obs_day_str = meta["day"]
    prev_day_str = meta.get("prev")
    ref_date = datetime.strptime(obs_day_str, "%Y-%m-%d")

    cat_meta = {c["key"]: c for c in meta["categories"]}

    candidates: List[Dict[str, Any]] = []
    seen_ids = set()
    excluded_stats = Counter()

    for key, rows in index.items():
        cinfo = cat_meta[key]
        # 열매(Fruit) 제외 (요구사항 4.5)
        if cinfo["tab"] == "Fruit":
            excluded_stats["fruit_category"] += len(rows)
            continue

        norm_cat = CATEGORY_MAP.get(key)
        if not norm_cat:
            excluded_stats["unmapped_category"] += len(rows)
            continue

        detail_path = cache_dir / "detail" / f"{key}.json"
        detail_map = fetch_cached_json(f"data/detail/{key}.json", detail_path, session)

        for r in rows:
            idx = int(r[0])
            name_ja = r[1]
            rar_code = int(r[2])
            wish = int(r[3]) if r[3] is not None else None
            release_year = int(r[4]) if len(r) > 4 and r[4] not in (None, 0) else None
            wish_delta = int(r[5]) if len(r) > 5 and r[5] is not None else None

            item_id = f"{key}/{idx:05d}"
            if item_id in seen_ids:
                excluded_stats["duplicate_id"] += 1
                continue
            seen_ids.add(item_id)

            d = detail_map.get(str(idx), ["", "", "", ""])
            desc_ja = d[0] if len(d) > 0 and d[0] else ""
            start_date = d[1] if len(d) > 1 and d[1] else ""
            end_date = d[2] if len(d) > 2 and d[2] else ""
            gacha_name = d[3] if len(d) > 3 and d[3] else ""

            tradeable, tradeable_status = check_tradeable(desc_ja)
            if tradeable is False:
                excluded_stats["confirmed_non_tradeable"] += 1
                continue

            dur_days = None
            if start_date and end_date:
                dur_days = (
                    datetime.strptime(end_date, "%Y-%m-%d")
                    - datetime.strptime(start_date, "%Y-%m-%d")
                ).days

            channel, subchannel = classify_acquisition(
                gacha_name, desc_ja, name_ja, start_date, end_date, dur_days
            )
            sale_status, sale_dur, days_rel, days_end = classify_sale_status(
                channel, start_date, end_date, ref_date
            )

            if wish_delta is None:
                wish_trend = "unknown"
            elif wish_delta > 0:
                wish_trend = "rising"
            elif wish_delta < 0:
                wish_trend = "falling"
            else:
                wish_trend = "stable"

            sub_cat_ja = " / ".join(
                [p for p in [cinfo["category"], cinfo["subcategory"]] if p]
            ) or cinfo["tab"]

            candidates.append(
                {
                    "item_id": item_id,
                    "category_key": key,
                    "item_index": idx,
                    "name_ja": name_ja,
                    "rarity": RARITY_CODE_MAP[rar_code],
                    "rarity_raw": RARITY_RAW_MAP[rar_code],
                    "wish_count": wish,
                    "wish_delta": wish_delta,
                    "wish_trend": wish_trend,
                    "release_year": release_year,
                    "major_category": cinfo["tab"],
                    "sub_category_ja": sub_cat_ja,
                    "normalized_category": norm_cat,
                    "acquisition_channel": channel,
                    "acquisition_channel_ko": CHANNEL_KO_MAP[channel],
                    "acquisition_subchannel": subchannel,
                    "gacha_or_source_name": gacha_name or None,
                    "sale_start_date": start_date or None,
                    "sale_end_date": end_date or None,
                    "sale_status": sale_status,
                    "sale_duration_days": sale_dur,
                    "days_since_release": days_rel,
                    "days_since_sale_end": days_end,
                    "tradeable": tradeable,
                    "tradeable_status": tradeable_status,
                    "description_ja": desc_ja or None,
                    "detail_url": f"{BASE_URL}item/{key}/{idx:05d}.html",
                    "image_url": f"{BASE_URL}img/400/{key}/{idx:05d}.webp",
                }
            )

    # 동일 희귀도 내 위시 카운트 백분위 및 구간(low/mid/high) 계산
    # 위시 카운트가 누락(None)된 아이템은 0으로 처리하지 않고 백분위 계산에서 제외
    rarity_groups = defaultdict(list)
    for idx_c, item in enumerate(candidates):
        if item["wish_count"] is not None:
            rarity_groups[item["rarity"]].append((idx_c, item["wish_count"]))

    rarity_cutoffs = {}
    for rar, pairs in rarity_groups.items():
        vals = np.array([v for _, v in pairs], dtype=float)
        # 순위 기반 백분위 (0~100, 동일 값은 평균 순위)
        order = np.argsort(vals)
        ranks = np.empty_like(vals)
        # tie-aware rank
        sorted_vals = vals[order]
        n = len(vals)
        i = 0
        while i < n:
            j = i
            while j + 1 < n and sorted_vals[j + 1] == sorted_vals[i]:
                j += 1
            avg_rank = (i + j) / 2.0
            for k in range(i, j + 1):
                ranks[order[k]] = avg_rank
            i = j + 1
        pcts = (ranks / (n - 1)) * 100.0 if n > 1 else np.full(n, 50.0)

        p33 = float(np.percentile(vals, 33.3333))
        p66 = float(np.percentile(vals, 66.6667))
        rarity_cutoffs[rar] = {
            "count": n,
            "min": int(np.min(vals)),
            "p33_3": round(p33, 2),
            "p66_7": round(p66, 2),
            "max": int(np.max(vals)),
        }

        for pos, (cand_idx, _) in enumerate(pairs):
            p = round(float(pcts[pos]), 4)
            candidates[cand_idx]["wish_percentile_in_rarity"] = p
            if p < 33.3333:
                tier = "low"
            elif p < 66.6667:
                tier = "mid"
            else:
                tier = "high"
            candidates[cand_idx]["wish_tier_in_rarity"] = tier

    for item in candidates:
        if item["wish_count"] is None:
            item["wish_percentile_in_rarity"] = None
            item["wish_tier_in_rarity"] = None

    summary = {
        "source_observed_date": obs_day_str,
        "source_previous_date": prev_day_str,
        "reference_date": obs_day_str,
        "total_site_items": meta["total"],
        "total_candidates": len(candidates),
        "excluded_counts": dict(excluded_stats),
        "rarity_wish_cutoffs": rarity_cutoffs,
        "counts_by_rarity": dict(Counter(x["rarity"] for x in candidates)),
        "counts_by_channel": dict(Counter(x["acquisition_channel"] for x in candidates)),
        "counts_by_subchannel": dict(Counter(x["acquisition_subchannel"] for x in candidates)),
        "counts_by_category": dict(Counter(x["normalized_category"] for x in candidates)),
        "counts_by_sale_status": dict(Counter(x["sale_status"] for x in candidates)),
        "counts_by_wish_trend": dict(Counter(x["wish_trend"] for x in candidates)),
        "cross_rarity_x_channel": {
            f"{r}__{c}": cnt
            for (r, c), cnt in sorted(
                Counter((x["rarity"], x["acquisition_channel"]) for x in candidates).items()
            )
        },
        "cross_wish_tier_x_channel": {
            f"{t}__{c}": cnt
            for (t, c), cnt in sorted(
                Counter((x["wish_tier_in_rarity"], x["acquisition_channel"]) for x in candidates).items()
            )
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump({"summary": summary, "candidates": candidates}, f, ensure_ascii=False)

    return summary


if __name__ == "__main__":
    base = Path("/working_dir/c_c572845f2cd28a12/artifacts/file_generation/ttl=63d/intermediate")
    cache_dir = base / "cache"
    out_path = base / "candidates.json"
    summary = build_candidates(cache_dir, out_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
