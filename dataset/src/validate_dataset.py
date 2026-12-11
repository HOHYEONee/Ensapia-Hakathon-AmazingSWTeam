#!/usr/bin/env python3
"""
작업 4: 최종 데이터셋 검증 스크립트 (validation_report.json 생성)

- 수량 및 중복 검사
- 모든 단변량·교차 분포 검증
- JSON Schema(schema.json) 자료형 및 날짜 형식 검증
- 메타데이터 필드별 결측률 산출
- 원본 HTML 추출 데이터(items_raw.json)와 정규화 데이터(items.json) 간 일치 여부 전수 검사
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import jsonschema

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

AGGREGATE_SHOP_NAMES = {
    None,
    "",
    "ヤミショップ",
    "グレデリーショップ",
    "コラボショップ",
    "COLLABSHOP",
    "というわけではないのでしょうかもしれませんが、",
}


def validate_dataset(
    items_path: Path,
    raw_path: Path,
    schema_path: Path,
    sample_path: Path,
    report_out_path: Path,
) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = json.loads(items_path.read_text(encoding="utf-8"))
    raw_items: List[Dict[str, Any]] = json.loads(raw_path.read_text(encoding="utf-8"))
    schema: Dict[str, Any] = json.loads(schema_path.read_text(encoding="utf-8"))
    sample_items: List[Dict[str, Any]] = json.loads(sample_path.read_text(encoding="utf-8"))

    # 1. JSON Schema 검증 (items.json 및 sample_items.json)
    validator = jsonschema.Draft202012Validator(schema)
    schema_errors_items = [e.message for e in validator.iter_errors(items)]
    schema_errors_samples = [e.message for e in validator.iter_errors(sample_items)]

    # 2. 수량 및 중복 검증
    item_ids = [x["item_id"] for x in items]
    names_ja = [x["name_ja"] for x in items]
    urls = [x["detail_url"] for x in items]
    dup_ids = [k for k, v in Counter(item_ids).items() if v > 1]
    dup_names = [k for k, v in Counter(names_ja).items() if v > 1]
    dup_urls = [k for k, v in Counter(urls).items() if v > 1]

    # 3. 날짜 형식 검증
    date_fields = [
        "wish_observed_date",
        "wish_previous_date",
        "sale_start_date",
        "sale_end_date",
        "source_observed_date",
        "reference_date_for_calculations",
    ]
    date_format_errors = []
    for x in items:
        for df in date_fields:
            val = x.get(df)
            if val is not None and not DATE_RE.match(val):
                date_format_errors.append({"item_id": x["item_id"], "field": df, "value": val})
        for h in x.get("wish_count_history", []):
            if not DATE_RE.match(h["date"]):
                date_format_errors.append({"item_id": x["item_id"], "field": "wish_count_history.date", "value": h["date"]})

    # 4. 분포 집계
    dist_rarity = dict(Counter(x["rarity"] for x in items))
    dist_wish_tier = dict(Counter(x["wish_tier_in_rarity"] for x in items))
    dist_channel = dict(Counter(x["acquisition_channel"] for x in items))
    dist_subchannel = dict(Counter(x["acquisition_subchannel"] for x in items))
    dist_sale_status = dict(Counter(x["sale_status"] for x in items))
    dist_category = dict(Counter(x["normalized_category"] for x in items))
    dist_wish_trend = dict(Counter(x["wish_count_trend"] for x in items))

    cross_rar_wish = {
        f"{r} x {w}": c
        for (r, w), c in sorted(Counter((x["rarity"], x["wish_tier_in_rarity"]) for x in items).items())
    }
    cross_rar_ch = {
        f"{r} x {ch}": c
        for (r, ch), c in sorted(Counter((x["rarity"], x["acquisition_channel"]) for x in items).items())
    }
    cross_wish_ch = {
        f"{w} x {ch}": c
        for (w, ch), c in sorted(Counter((x["wish_tier_in_rarity"], x["acquisition_channel"]) for x in items).items())
    }

    # 판매 종료 경과 기간 상세 구간 분포
    ended_buckets = Counter()
    for x in items:
        d_end = x.get("days_since_sale_end")
        if x["sale_status"] == "non_standard_period":
            ended_buckets["non_standard_period"] += 1
        elif x["sale_status"] == "on_sale":
            ended_buckets["on_sale (0 days ended)"] += 1
        elif d_end is not None:
            if d_end < 180:
                ended_buckets["ended_0_to_6m (<180d)"] += 1
            elif d_end < 365:
                ended_buckets["ended_6m_to_1y (180-364d)"] += 1
            elif d_end < 730:
                ended_buckets["ended_1y_to_2y (365-729d)"] += 1
            elif d_end < 1095:
                ended_buckets["ended_2y_to_3y (730-1094d)"] += 1
            else:
                ended_buckets["ended_3y_plus (>=1095d)"] += 1

    # 가챠 및 테마 분포
    named_gachas = Counter(
        x["gacha_or_source_name"]
        for x in items
        if x["gacha_or_source_name"] not in AGGREGATE_SHOP_NAMES
    )
    all_sources = Counter(x["gacha_or_source_name"] or "(none / free_promo)" for x in items)

    # 5. 메타데이터 필드별 결측률
    all_keys = list(items[0].keys())
    missing_rates = {}
    for k in all_keys:
        if k in ("field_provenance", "missing_fields"):
            continue
        null_cnt = sum(1 for x in items if x.get(k) is None or (isinstance(x.get(k), list) and len(x.get(k)) == 0))
        missing_rates[k] = {
            "missing_count": null_cnt,
            "missing_rate_pct": round((null_cnt / len(items)) * 100.0, 2),
        }

    # 6. 원본 HTML 페이지(items_raw.json)와 정규화 데이터(items.json) 일치 여부 전수 검증
    raw_by_id = {r["item_id"]: r for r in raw_items}
    source_mismatches = []
    for x in items:
        iid = x["item_id"]
        if iid not in raw_by_id:
            source_mismatches.append({"item_id": iid, "error": "missing_in_raw"})
            continue
        h = raw_by_id[iid]["from_detail_html"]
        checks = [
            ("name_ja", x["name_ja"], h["name_ja_page"]),
            ("wish_count_current", x["wish_count_current"], h["wish_count_page"]),
            ("wish_count_previous", x["wish_count_previous"], h["wish_count_previous"]),
            ("wish_count_delta", x["wish_count_delta"], h["wish_delta_page"]),
            ("overall_rank", x["overall_rank"], h["overall_rank"]),
            ("category_rank", x["category_rank"], h["category_rank"]),
            ("wish_observed_date", x["wish_observed_date"], h["observed_date_page"]),
            ("sale_start_date", x["sale_start_date"], h["sale_start_date_page"]),
            ("sale_end_date", x["sale_end_date"], h["sale_end_date_page"]),
            ("gacha_or_source_name", x["gacha_or_source_name"], h["gacha_name_page"]),
            ("description_ja", x["description_ja"], h["description_ja_page"]),
        ]
        for fname, v_norm, v_html in checks:
            if v_norm != v_html:
                source_mismatches.append(
                    {"item_id": iid, "field": fname, "normalized": v_norm, "raw_html": v_html}
                )

    all_passed = (
        len(items) == 100
        and len(dup_ids) == 0
        and len(dup_names) == 0
        and len(dup_urls) == 0
        and len(schema_errors_items) == 0
        and len(schema_errors_samples) == 0
        and len(date_format_errors) == 0
        and len(source_mismatches) == 0
    )

    report = {
        "overall_validation_passed": all_passed,
        "counts_and_uniqueness": {
            "total_items": len(items),
            "target_items": 100,
            "sample_items_count": len(sample_items),
            "duplicate_item_ids": dup_ids,
            "duplicate_names_ja": dup_names,
            "duplicate_urls": dup_urls,
        },
        "schema_and_format_checks": {
            "items_json_schema_valid": len(schema_errors_items) == 0,
            "items_json_schema_errors": schema_errors_items[:10],
            "sample_items_json_schema_valid": len(schema_errors_samples) == 0,
            "sample_items_json_schema_errors": schema_errors_samples[:10],
            "date_format_errors_count": len(date_format_errors),
            "date_format_errors": date_format_errors[:10],
        },
        "source_page_consistency": {
            "checked_items": len(items),
            "mismatch_count": len(source_mismatches),
            "mismatches": source_mismatches[:10],
        },
        "distributions": {
            "rarity": dist_rarity,
            "wish_tier_in_rarity": dist_wish_tier,
            "acquisition_channel": dist_channel,
            "acquisition_subchannel": dist_subchannel,
            "rarity_x_wish_tier": cross_rar_wish,
            "rarity_x_acquisition_channel": cross_rar_ch,
            "wish_tier_x_acquisition_channel": cross_wish_ch,
            "sale_status": dist_sale_status,
            "days_since_sale_end_buckets": dict(ended_buckets),
            "normalized_category": dist_category,
            "wish_count_trend": dist_wish_trend,
            "gacha_and_theme_diversity": {
                "unique_named_gachas": len(named_gachas),
                "max_items_per_named_gacha": max(named_gachas.values()) if named_gachas else 0,
                "top_sources_including_aggregate": dict(all_sources.most_common(12)),
            },
        },
        "missing_value_analysis": missing_rates,
        "uncollectible_fields_explanation": {
            "initial_cost": "Orca Games 도감은 가챠/상점 아이템의 GP·dd 가격을 제공하지 않으므로 전수 null 처리.",
            "currency_type": "Orca Games에 재화 가격 정보가 명시되지 않아 임의 추정을 배제하고 전수 null 처리.",
            "purchase_limit": "Orca Games에 구매 수량 제한 정보가 없어 전수 null 처리.",
            "revival_possible": "Orca Games에 복각 가능 여부 속성이 없어 전수 null 처리.",
            "revival_history": "Orca Games는 단일 販売期間만 표시하며 과거 복각 이력을 제공하지 않아 전수 null 처리.",
            "tradeable": "Orca Games에 교환 가능 여부가 명시되지 않아 전수 null(tradeable_status='unknown') 처리.",
        },
    }

    report_out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Validation passed: {all_passed}")
    print(f"  Schema errors (items/samples): {len(schema_errors_items)} / {len(schema_errors_samples)}")
    print(f"  Source HTML mismatches: {len(source_mismatches)}")
    print(f"  Date format errors: {len(date_format_errors)}")
    return report


if __name__ == "__main__":
    proj = Path("/working_dir/c_c572845f2cd28a12/artifacts/file_generation/ttl=63d/intermediate/livly_dataset")
    validate_dataset(
        items_path=proj / "items.json",
        raw_path=proj / "items_raw.json",
        schema_path=proj / "schema.json",
        sample_path=proj / "sample_items.json",
        report_out_path=proj / "validation_report.json",
    )
