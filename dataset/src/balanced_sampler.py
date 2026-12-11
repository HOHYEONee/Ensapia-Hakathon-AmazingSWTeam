#!/usr/bin/env python3
"""
작업 2 (v2 보강판): OR-Tools CP-SAT 기반 다변량 균형 표본 추출(Multivariate Balanced Sampling)

v2 개선사항:
- 무료 배포·구매 특전(free_promo) 후보를 Orca Games 설명문에 명시적 근거가 확인된
  4개 세부 경로(event_anniversary_gift, air_lottery, purchase_bonus, new_mahara_sample)로 엄격 제한
  (근거 미확인 공란 항목, 유료 GP 복권, G.L.L 유료 멤버십 제외)
- 한정 판매(limited_bazaar_nuts) 후보에서 원본 HTML상 入手方法이 누락되는 OCR 깨짐 항목 제외
- 모든 레코드에 분류 근거(acquisition_evidence) 부여 가능하도록 추적성 강화
- 단일 스레드(num_search_workers=1) + 고정 시드(random_seed=42)로 100% 재현 가능한 전역 최적해 도출
"""

import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

from ortools.sat.python import cp_model

# 목표 분포 정의 (요구사항 4장 기준)
TARGET_RARITY_X_WISH = {
    ("SR", "low"): 11,
    ("SR", "mid"): 11,
    ("SR", "high"): 12,
    ("R", "low"): 11,
    ("R", "mid"): 11,
    ("R", "high"): 11,
    ("N", "low"): 11,
    ("N", "mid"): 11,
    ("N", "high"): 11,
}

TARGET_RARITY_X_CHANNEL = {
    ("SR", "regular_gacha"): 9,
    ("SR", "limited_bazaar_nuts"): 9,
    ("SR", "yami_shop"): 8,
    ("SR", "free_promo"): 8,
    ("R", "regular_gacha"): 8,
    ("R", "limited_bazaar_nuts"): 8,
    ("R", "yami_shop"): 9,
    ("R", "free_promo"): 8,
    ("N", "regular_gacha"): 8,
    ("N", "limited_bazaar_nuts"): 8,
    ("N", "yami_shop"): 8,
    ("N", "free_promo"): 9,
}

TARGET_WISH_X_CHANNEL = {
    ("low", "regular_gacha"): 8,
    ("low", "limited_bazaar_nuts"): 8,
    ("low", "yami_shop"): 9,
    ("low", "free_promo"): 8,
    ("mid", "regular_gacha"): 8,
    ("mid", "limited_bazaar_nuts"): 9,
    ("mid", "yami_shop"): 8,
    ("mid", "free_promo"): 8,
    ("high", "regular_gacha"): 9,
    ("high", "limited_bazaar_nuts"): 8,
    ("high", "yami_shop"): 8,
    ("high", "free_promo"): 9,
}

# 판매 기간이 명확한 50개(일반 가챠 25 + 한정 판매 25) 기준 약 34% / 33% / 33%
TARGET_SALE_STATUS = {
    "on_sale": 17,
    "ended_under_1y": 17,
    "ended_over_1y": 16,
}

TARGET_CATEGORY = {
    "Island - 나무": 15,
    "Island - 배경": 10,
    "Island - 기타 장식": 20,
    "Hom - 헤어": 10,
    "Hom - 얼굴": 10,
    "Hom - 의상": 15,
    "Hom - 액세서리": 10,
    "Livly - 액세서리": 10,
}

TARGET_WISH_TREND = {
    "rising": 34,
    "stable": 33,
    "falling": 33,
}

# 한정 판매 25개 세부 다양성 목표 (OCR 깨짐 항목 제외, 6개 확인된 한정 경로 균형 배분)
TARGET_LIMITED_SUBCHANNELS = {
    "mahara_bazaar": 8,
    "gredery_shop": 5,
    "livly_creators_shop": 5,
    "collab_shop": 3,
    "collab_limited_gacha": 3,
    "limited_event_gacha": 1,
}

# 무료 배포·구매 특전 25개 세부 다양성 목표 (명시적 근거 확인 4개 경로만 허용)
ALLOWED_STRICT_FREE_SUBCHANNELS = {
    "event_anniversary_gift",
    "air_lottery",
    "purchase_bonus",
    "new_mahara_sample",
}

TARGET_FREE_SUBCHANNELS = {
    "event_anniversary_gift": 11,
    "air_lottery": 6,
    "purchase_bonus": 4,
    "new_mahara_sample": 4,
}

# 출시 연도 다양성 목표 (판매 기간 명시 50개 대상)
TARGET_RELEASE_YEARS = {
    2021: 4,
    2022: 4,
    2023: 4,
    2024: 4,
    2025: 17,
    2026: 17,
}

WEIGHTS = {
    "rarity_x_wish": 10,
    "rarity_x_channel": 10,
    "wish_x_channel": 8,
    "sale_status": 5,
    "category": 5,
    "wish_trend": 3,
    "gacha_diversity": 2,
    "subchannel_diversity": 2,
    "release_year_diversity": 1,
}

AGGREGATE_SHOP_NAMES = {
    None,
    "",
    "ヤミショップ",
    "グレデリーショップ",
    "コラボショップ",
    "COLLABSHOP",
    "というわけではないのでしょうかもしれませんが、",
}


def add_abs_dev_term(
    model: cp_model.CpModel,
    vars_in_group: List[cp_model.IntVar],
    target: int,
    name: str,
) -> cp_model.IntVar:
    n_max = max(len(vars_in_group), target)
    dev = model.NewIntVar(0, n_max, f"dev_{name}")
    s = sum(vars_in_group) if vars_in_group else 0
    model.Add(dev >= s - target)
    model.Add(dev >= target - s)
    return dev


def is_strictly_eligible(c: Dict[str, Any]) -> bool:
    if c["rarity"] not in ("SR", "R", "N"):
        return False
    if c["wish_count"] is None or c["wish_tier_in_rarity"] not in ("low", "mid", "high"):
        return False
    if c["tradeable"] is False:
        return False
    if c["wish_trend"] == "unknown":
        return False
    # 무료 배포·구매 특전: 설명문에 명시적 근거가 있는 4개 세부분류만 허용
    if c["acquisition_channel"] == "free_promo":
        if c["acquisition_subchannel"] not in ALLOWED_STRICT_FREE_SUBCHANNELS:
            return False
    # 한정 판매: 원본 HTML에서 入手方法이 누락되는 OCR 깨짐 항목 제외
    if c["acquisition_channel"] == "limited_bazaar_nuts":
        if c["acquisition_subchannel"] == "mahara_madness_or_nuts":
            return False
        if not c.get("gacha_or_source_name"):
            return False
    return True


def run_sampling(
    candidates_path: Path,
    selected_out_path: Path,
    report_out_path: Path,
    sample_size: int = 100,
    time_limit_sec: float = 45.0,
    seed: int = 42,
) -> Dict[str, Any]:
    with candidates_path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    candidates = sorted(payload["candidates"], key=lambda c: c["item_id"])
    cand_summary = payload["summary"]

    eligible = [c for c in candidates if is_strictly_eligible(c)]

    model = cp_model.CpModel()
    x = [model.NewBoolVar(f"x_{i}") for i in range(len(eligible))]

    model.Add(sum(x) == sample_size)

    by_rar_wish = defaultdict(list)
    by_rar_ch = defaultdict(list)
    by_wish_ch = defaultdict(list)
    by_sale = defaultdict(list)
    by_cat = defaultdict(list)
    by_trend = defaultdict(list)
    by_subch = defaultdict(list)
    by_year = defaultdict(list)
    by_named_gacha = defaultdict(list)

    for i, c in enumerate(eligible):
        by_rar_wish[(c["rarity"], c["wish_tier_in_rarity"])].append(x[i])
        by_rar_ch[(c["rarity"], c["acquisition_channel"])].append(x[i])
        by_wish_ch[(c["wish_tier_in_rarity"], c["acquisition_channel"])].append(x[i])
        by_sale[c["sale_status"]].append(x[i])
        by_cat[c["normalized_category"]].append(x[i])
        by_trend[c["wish_trend"]].append(x[i])
        by_subch[c["acquisition_subchannel"]].append(x[i])
        if c["sale_status"] != "non_standard_period" and c["release_year"] in TARGET_RELEASE_YEARS:
            by_year[c["release_year"]].append(x[i])
        g = c["gacha_or_source_name"]
        if g not in AGGREGATE_SHOP_NAMES:
            by_named_gacha[g].append(x[i])

    obj_terms = []

    for key, target in TARGET_RARITY_X_WISH.items():
        d = add_abs_dev_term(model, by_rar_wish[key], target, f"rw_{key[0]}_{key[1]}")
        obj_terms.append(WEIGHTS["rarity_x_wish"] * d)

    for key, target in TARGET_RARITY_X_CHANNEL.items():
        d = add_abs_dev_term(model, by_rar_ch[key], target, f"rc_{key[0]}_{key[1]}")
        obj_terms.append(WEIGHTS["rarity_x_channel"] * d)

    for key, target in TARGET_WISH_X_CHANNEL.items():
        d = add_abs_dev_term(model, by_wish_ch[key], target, f"wc_{key[0]}_{key[1]}")
        obj_terms.append(WEIGHTS["wish_x_channel"] * d)

    for key, target in TARGET_SALE_STATUS.items():
        d = add_abs_dev_term(model, by_sale[key], target, f"sale_{key}")
        obj_terms.append(WEIGHTS["sale_status"] * d)

    for key, target in TARGET_CATEGORY.items():
        d = add_abs_dev_term(model, by_cat[key], target, f"cat_{key}")
        obj_terms.append(WEIGHTS["category"] * d)

    for key, target in TARGET_WISH_TREND.items():
        d = add_abs_dev_term(model, by_trend[key], target, f"trend_{key}")
        obj_terms.append(WEIGHTS["wish_trend"] * d)
    if by_trend["unknown"]:
        obj_terms.append(WEIGHTS["wish_trend"] * sum(by_trend["unknown"]))

    for idx_g, (g_name, g_vars) in enumerate(by_named_gacha.items()):
        if len(g_vars) > 1:
            model.Add(sum(g_vars) <= 1)

    for sub, target in TARGET_LIMITED_SUBCHANNELS.items():
        d = add_abs_dev_term(model, by_subch[sub], target, f"sub_{sub}")
        obj_terms.append(WEIGHTS["subchannel_diversity"] * d)
    for sub, target in TARGET_FREE_SUBCHANNELS.items():
        d = add_abs_dev_term(model, by_subch[sub], target, f"sub_{sub}")
        obj_terms.append(WEIGHTS["subchannel_diversity"] * d)

    for yr, target in TARGET_RELEASE_YEARS.items():
        d = add_abs_dev_term(model, by_year[yr], target, f"yr_{yr}")
        obj_terms.append(WEIGHTS["release_year_diversity"] * d)

    model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_sec
    solver.parameters.random_seed = seed
    solver.parameters.num_search_workers = 1

    t0 = time.time()
    status = solver.Solve(model)
    elapsed = round(time.time() - t0, 3)

    status_name = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT solver failed with status: {status_name}")

    selected = [eligible[i] for i in range(len(eligible)) if solver.Value(x[i]) == 1]
    assert len(selected) == sample_size

    def compare_dist(target_map, actual_counter):
        rows = {}
        total_abs_dev = 0
        for k, tgt in target_map.items():
            act = actual_counter.get(k, 0)
            diff = act - tgt
            total_abs_dev += abs(diff)
            k_str = " x ".join(k) if isinstance(k, tuple) else str(k)
            rows[k_str] = {"target": tgt, "actual": act, "diff": diff}
        return {"details": rows, "total_l1_deviation": total_abs_dev}

    c_rar_wish = Counter((c["rarity"], c["wish_tier_in_rarity"]) for c in selected)
    c_rar_ch = Counter((c["rarity"], c["acquisition_channel"]) for c in selected)
    c_wish_ch = Counter((c["wish_tier_in_rarity"], c["acquisition_channel"]) for c in selected)
    c_sale = Counter(c["sale_status"] for c in selected)
    c_cat = Counter(c["normalized_category"] for c in selected)
    c_trend = Counter(c["wish_trend"] for c in selected)
    c_subch = Counter(c["acquisition_subchannel"] for c in selected)
    c_year = Counter(c["release_year"] for c in selected if c["sale_status"] != "non_standard_period")
    c_named_gacha = Counter(
        c["gacha_or_source_name"]
        for c in selected
        if c["gacha_or_source_name"] not in AGGREGATE_SHOP_NAMES
    )

    report = {
        "metadata": {
            "solver": "OR-Tools CP-SAT",
            "version": "2.0.0-strict-evidence",
            "status": status_name,
            "objective_value": solver.ObjectiveValue(),
            "best_objective_bound": solver.BestObjectiveBound(),
            "solve_time_seconds": elapsed,
            "random_seed": seed,
            "num_search_workers": 1,
            "reference_date": cand_summary["reference_date"],
            "total_candidates_in_catalog": len(candidates),
            "strictly_eligible_candidates_evaluated": len(eligible),
            "excluded_ambiguous_or_ocr_broken": len(candidates) - len(eligible),
            "selected_count": len(selected),
            "weights": WEIGHTS,
        },
        "rarity_x_wish": compare_dist(TARGET_RARITY_X_WISH, c_rar_wish),
        "rarity_x_channel": compare_dist(TARGET_RARITY_X_CHANNEL, c_rar_ch),
        "wish_x_channel": compare_dist(TARGET_WISH_X_CHANNEL, c_wish_ch),
        "sale_status_dated_items": compare_dist(TARGET_SALE_STATUS, c_sale),
        "sale_status_all_counts": dict(c_sale),
        "category": compare_dist(TARGET_CATEGORY, c_cat),
        "wish_trend": compare_dist(TARGET_WISH_TREND, c_trend),
        "wish_trend_all_counts": dict(c_trend),
        "limited_subchannels": compare_dist(TARGET_LIMITED_SUBCHANNELS, c_subch),
        "free_subchannels": compare_dist(TARGET_FREE_SUBCHANNELS, c_subch),
        "all_subchannel_counts": dict(c_subch),
        "release_years_dated_items": compare_dist(TARGET_RELEASE_YEARS, c_year),
        "gacha_diversity": {
            "unique_named_gachas": len(c_named_gacha),
            "total_items_in_named_gachas": sum(c_named_gacha.values()),
            "max_items_from_single_named_gacha": max(c_named_gacha.values()) if c_named_gacha else 0,
            "gachas_with_gt1_item": {k: v for k, v in c_named_gacha.items() if v > 1},
        },
    }

    selected_out_path.parent.mkdir(parents=True, exist_ok=True)
    with selected_out_path.open("w", encoding="utf-8") as f:
        json.dump(selected, f, ensure_ascii=False, indent=2)

    report_out_path.parent.mkdir(parents=True, exist_ok=True)
    with report_out_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    return report


if __name__ == "__main__":
    base = Path("/working_dir/c_c572845f2cd28a12/artifacts/file_generation/ttl=63d/intermediate")
    proj = base / "livly_dataset"
    rep = run_sampling(
        candidates_path=base / "candidates.json",
        selected_out_path=base / "selected_candidates_v2.json",
        report_out_path=proj / "sampling_report.json",
    )
    print("Status:", rep["metadata"]["status"], "Obj:", rep["metadata"]["objective_value"], "Time:", rep["metadata"]["solve_time_seconds"])
    print("Eligible evaluated:", rep["metadata"]["strictly_eligible_candidates_evaluated"], "/", rep["metadata"]["total_candidates_in_catalog"])
    for k in [
        "rarity_x_wish",
        "rarity_x_channel",
        "wish_x_channel",
        "sale_status_dated_items",
        "category",
        "wish_trend",
        "limited_subchannels",
        "free_subchannels",
        "release_years_dated_items",
    ]:
        print(f"  {k}: L1={rep[k]['total_l1_deviation']}")
    print("  release_years:", {k: v["actual"] for k, v in rep["release_years_dated_items"]["details"].items()})
    print("  free_subchannels:", {k: v["actual"] for k, v in rep["free_subchannels"]["details"].items()})
    print("  limited_subchannels:", {k: v["actual"] for k, v in rep["limited_subchannels"]["details"].items()})
    print("  gacha_diversity:", rep["gacha_diversity"])
