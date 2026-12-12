"""Coverage / missing-value / duplicate / reproducibility report for the generated scenario files.

Usage (repository root):
    python3 scenarios/scenario_report.py            # writes scenarios/scenario_report.{json,md}
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "engine"))

import scenario_generator as gen  # noqa: E402
from exchange_engine import TradeEngine  # noqa: E402

PREFIXES = (20, 100, 300)
DIMS = ("shape", "wishlist_state", "rule_status", "wish_relation", "wish_direction", "rarity_relation",
        "route_relation", "sale_relation", "tree_mix", "bundle_pattern")
CROSS = (("shape", "wishlist_state"), ("shape", "rule_status"), ("shape", "wish_relation"),
         ("wishlist_state", "rule_status"), ("wishlist_state", "wish_relation"), ("rule_status", "wish_relation"),
         ("rarity_relation", "wish_relation"), ("route_relation", "rule_status"), ("tree_mix", "shape"))
EXPECT_OFFICIAL = {"valid": "passed_on_inputs", "official_violation": "blocked", "official_unknown": "unknown"}
EXPECT_RULES = {"none": {"none_provided"}, "satisfied": {"matched"},
                "violated": {"required_mismatch", "preference_mismatch"}, "unknown": {"unknown"}}


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def null_paths(value, path="$", out=None):
    out = Counter() if out is None else out
    if value is None:
        out[path] += 1
    elif isinstance(value, dict):
        for k, v in value.items():
            null_paths(v, f"{path}.{'*' if path.endswith(('.inventory', '.tradeability')) else k}", out)
    return out


def build(directory):
    d = Path(directory)
    normal, edges = read_jsonl(d / "scenarios.jsonl"), read_jsonl(d / "edge_scenarios.jsonl")
    sample = read_jsonl(d / "sample_scenarios.jsonl")
    prov = normal[0]["provenance"]
    items = gen.Items(gen.ROOT / prov["item_dataset"], gen.timestamp(prov["evaluated_at"]))
    schema = json.loads((d / "scenario_schema.json").read_text(encoding="utf-8"))
    problems = gen.check(normal + edges, items, schema)

    prefixes = [n for n in PREFIXES if n <= len(normal)] or [len(normal)]
    dist = {dim: {str(n): dict(sorted(Counter(r["tags"][dim] for r in normal[:n]).items())) for n in prefixes}
            for dim in DIMS}
    cross = {f"{a} x {b}": dict(sorted(Counter(f"{r['tags'][a]} | {r['tags'][b]}" for r in normal).items()))
             for a, b in CROSS}

    def lines(r):
        return r["request"]["proposal"]["give"] + r["request"]["proposal"]["receive"]

    use = Counter(x["item_id"] for r in normal for x in lines(r))
    first100 = {x["item_id"] for r in normal[:100] for x in lines(r)}
    rules = [x for r in normal for x in (r["request"]["counterparty"]["rules"] or [])]
    groups = Counter(r["group_id"] for r in normal)
    exact = Counter(json.dumps(r["request"]["proposal"], sort_keys=True) for r in normal)
    pairs = [r for r in normal if r["orientation"] == "reversed"]
    pair_ok = all(next(b for b in normal if b["scenario_id"] == r["pair_of"])["group_id"] == r["group_id"] for r in pairs)
    contradictions = sum(
        1 for r in normal
        if {x["value"] for x in (r["request"]["counterparty"]["rules"] or []) if x["kind"] == "forbid_received_item"}
        & set(r["request"]["counterparty"]["wishlist"] or []))

    engine = TradeEngine.from_files()
    mismatches = []
    violation_strength = Counter()
    for r in normal + edges:
        res = engine.analyze(r["request"])["validation"]
        if r["track"] == "valid" and r["tags"]["rule_status"] == "violated":
            violation_strength["required" if res["preference_status"] == "required_mismatch" else "preferred"] += 1
        if res["official_status"] != EXPECT_OFFICIAL[r["track"]]:
            mismatches.append([r["scenario_id"], "official", r["track"], res["official_status"]])
        if r["track"] == "valid" and res["preference_status"] not in EXPECT_RULES[r["tags"]["rule_status"]]:
            mismatches.append([r["scenario_id"], "rules", r["tags"]["rule_status"], res["preference_status"]])

    nulls = Counter()
    for r in normal:
        null_paths(r["request"], out=nulls)
    edge_nulls = Counter()
    for r in edges:
        null_paths(r["request"], out=edge_nulls)

    def sha(name):
        return hashlib.sha256((d / name).read_bytes()).hexdigest()

    return {
        "seed": prov["seed"], "evaluated_at": prov["evaluated_at"], "generator_version": prov["generator_version"],
        "item_dataset_sha256": prov["item_dataset_sha256"],
        "files": {n: {"records": c, "sha256": sha(n)} for n, c in (
            ("scenarios.jsonl", len(normal)), ("sample_scenarios.jsonl", len(sample)),
            ("edge_scenarios.jsonl", len(edges)))},
        "commands": ["python3 scenarios/scenario_generator.py",
                     "python3 scenarios/scenario_generator.py --count 100 --out /tmp/s100",
                     "python3 scenarios/scenario_report.py",
                     'python3 -m unittest discover -s scenarios -p "test_*.py" -v'],
        "validity": {"problems": len(problems), "examples": problems[:10],
                     "pilot_equals_first_20": sample == normal[:gen.PILOT],
                     "forbid_vs_wishlist_contradictions": contradictions},
        "engine_consistency": {"checked": len(normal) + len(edges), "mismatches": len(mismatches),
                               "examples": mismatches[:10],
                               "note": "Inputs behave as designed under the engine's deterministic checks. Not a label."},
        "distribution_by_prefix": dist,
        "cross_tabs_300": cross,
        "boundary_tags": dict(sorted(Counter(b for r in normal for b in r["tags"]["boundary"]).items())),
        "rule_kinds": dict(sorted(Counter(x["kind"] for x in rules).items())),
        "rule_strength_in_violations": dict(sorted(violation_strength.items())),
        "rules_per_scenario": dict(sorted(Counter(len(r["request"]["counterparty"]["rules"] or []) for r in normal).items())),
        "unparsed_phrases": dict(Counter(x["profile_text"] for x in rules if x["kind"] == "unparsed").most_common()),
        "items": {"catalog": len(items.ids), "used_in_300": len(use), "used_in_first_100": len(first100),
                  "max_use": max(use.values()), "min_use": min(use.values()),
                  "unused": sorted(set(items.ids) - set(use))},
        "duplicates": {"exact_duplicate_proposals": sum(v - 1 for v in exact.values() if v > 1),
                       "groups": len(groups), "reversed_pairs": len(pairs), "pairs_share_group_id": pair_ok,
                       "edge_groups_also_in_normal": len({r["group_id"] for r in edges} & set(groups))},
        "edge_track_detail": dict(sorted(Counter(f"{r['track']} / {r['track_detail']}" for r in edges).items())),
        "null_fields_normal": dict(sorted(nulls.items())),
        "null_fields_edge": dict(sorted(edge_nulls.items())),
        "labels_included": False,
    }


def table(counter, total=None):
    rows = ["| 값 | 개수 |" + (" 비율 |" if total else ""), "|---|---:|" + ("---:|" if total else "")]
    for k, v in counter.items():
        rows.append(f"| {k} | {v} |" + (f" {v / total:.0%} |" if total else ""))
    return "\n".join(rows)


def markdown(r):
    n = r["files"]["scenarios.jsonl"]["records"]
    prefixes = list(next(iter(r["distribution_by_prefix"].values())).keys())
    out = [
        "# 교환 시나리오 보고서",
        "",
        "수락·거절·보류 레이블과 페르소나는 포함하지 않습니다.",
        "",
        "## 요약",
        "",
        f"- 정상 시나리오 `scenarios.jsonl` **{n}건** · Pilot `sample_scenarios.jsonl` {r['files']['sample_scenarios.jsonl']['records']}건 (= 정상의 앞 20건: {r['validity']['pilot_equals_first_20']}) · 예외 `edge_scenarios.jsonl` {r['files']['edge_scenarios.jsonl']['records']}건",
        f"- seed `{r['seed']}` · 평가 시각 `{r['evaluated_at']}` (items.json 위시 관측일과 같음) · 생성기 v{r['generator_version']}",
        f"- 아이템 데이터셋 sha256 `{r['item_dataset_sha256']}`",
        f"- 스키마·참조·정상 조건 위반: **{r['validity']['problems']}건** · 금지 아이템과 상대 위시리스트 충돌: **{r['validity']['forbid_vs_wishlist_contradictions']}건**",
        f"- 엔진 정합성 불일치: **{r['engine_consistency']['mismatches']} / {r['engine_consistency']['checked']}** (입력이 설계대로 동작하는지 확인. 레이블 아님)",
        f"- 아이템: 300건에서 {r['items']['used_in_300']}/{r['items']['catalog']}종, 앞 100건에서 {r['items']['used_in_first_100']}종 사용 · 아이템당 {r['items']['min_use']}~{r['items']['max_use']}회",
        f"- 중복 제안 {r['duplicates']['exact_duplicate_proposals']}건 · group_id {r['duplicates']['groups']}개 · 방향 반전 쌍 {r['duplicates']['reversed_pairs']}쌍 (같은 group_id: {r['duplicates']['pairs_share_group_id']})",
        "",
        "## 파일과 재현",
        "",
        "| 파일 | 건수 | sha256 |",
        "|---|---:|---|",
    ]
    out += [f"| `{k}` | {v['records']} | `{v['sha256'][:16]}…` |" for k, v in r["files"].items()]
    out += ["", "같은 데이터셋·seed·인자로 다시 실행하면 위 해시가 그대로 나옵니다. `--count 100`으로 만든 정상셋은 300건 파일의 앞 100줄과 같습니다.", "", "```sh"]
    out += r["commands"] + ["```", "", "## 핵심 분포 (앞 N건 누적)", ""]
    for dim, by_n in r["distribution_by_prefix"].items():
        values = sorted({v for counts in by_n.values() for v in counts})
        out += [f"### {dim}", "", "| 값 | " + " | ".join(prefixes) + " |", "|---|" + "---:|" * len(prefixes)]
        out += [f"| {v} | " + " | ".join(str(by_n[p].get(v, 0)) for p in prefixes) + " |" for v in values]
        out.append("")
    out += ["## 교차 분포 (300건)", "",
            "1:1과 1:N은 내가 주는 아이템이 하나뿐이라 위시리스트 부분 일치(partial)가 구조적으로 나올 수 없습니다.", ""]
    for name, counter in r["cross_tabs_300"].items():
        out += [f"### {name}", "", table(counter), ""]
    out += ["## 경계 사례 태그", "", "한 시나리오에 여러 개가 붙을 수 있습니다. 정답이 아니라 페르소나 판단이 갈릴 만한 지점 표시입니다.", "",
            table(r["boundary_tags"], n), "", "## 로컬 룰", "", "### 종류", "", table(r["rule_kinds"]), "",
            "### 시나리오당 개수", "", table(r["rules_per_scenario"], n), "",
            "### 위반 시나리오의 위반 강도", "", table(r["rule_strength_in_violations"]), "",
            "### 자유 문구 룰 (unparsed)", "", table(r["unparsed_phrases"]), "",
            "## 예외셋", "", "공식 조건 하나만 깨뜨리거나(violation), 입력 하나만 null로 둡니다(unknown).", "",
            table(r["edge_track_detail"]), "",
            f"예외셋의 아이템 조합 중 정상셋과 같은 group_id: {r['duplicates']['edge_groups_also_in_normal']}건. 분할 시 정상·예외를 함께 group_id로 묶으세요.", "",
            "## 결측(null) 필드", "", "### 정상셋", "",
            "정상셋의 null은 상대 위시리스트 미확인, 로컬 룰 미제공, 요청 시각(draft)처럼 의도된 값입니다.", "",
            "| 경로 | 횟수 |", "|---|---:|"]
    out += [f"| `{k}` | {v} |" for k, v in r["null_fields_normal"].items()]
    out += ["", "### 예외셋", "", "| 경로 | 횟수 |", "|---|---:|"]
    out += [f"| `{k}` | {v} |" for k, v in r["null_fields_edge"].items()]
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=Path, default=HERE)
    args = ap.parse_args(argv)
    report = build(args.dir)
    (args.dir / "scenario_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8", newline="\n")
    (args.dir / "scenario_report.md").write_text(markdown(report), encoding="utf-8", newline="\n")
    print(f"problems {report['validity']['problems']}, engine mismatches {report['engine_consistency']['mismatches']}, "
          f"items used {report['items']['used_in_300']}/{report['items']['catalog']}")


if __name__ == "__main__":
    main()
