"""Public in-process API used by the HTTP adapter and simulation."""

from collections import Counter

from .catalog import DATA, fingerprint, load_catalog
from .comparison import compare, item_source
from .contract import timestamp, validate_request
from .explain import Explainer
from .retrieval import KnowledgeIndex
from .rules import VERSION, validate_trade


def source(key, kind, title, summary=None, url=None, checked=None, locator=None, access=None):
    return {"id": key, "kind": kind, "title": title, "summary": summary, "url": url,
            "verified_on": checked, "locator": locator, "access": access}


LOCAL_SOURCES = [
    source("input.proposal", "input", "입력 · 교환 제안", locator="$.proposal, $.are_friends, $.request_state"),
    source("input.user", "input", "입력 · 내 프로필", locator="$.user"),
    source("input.counterparty", "input", "입력 · 상대 프로필과 마이룰", locator="$.counterparty"),
    source("policy.inventory", "engine_policy", "엔진 · 중복 보유 계산", "교환 수량에 보유할 한 개를 더해 계산합니다."),
    source("policy.quantity", "engine_policy", "엔진 · 8개 집계 범위",
           "한쪽이 8개 초과면 실패로 처리하고 합계만 8개 초과면 게임 내 확인으로 남깁니다."),
    source("policy.comparison", "engine_policy", "엔진 · 위시 차이 표시",
           "비교 가능한 관측값의 차이가 두 배 이상이면 방향성 재확인 신호를 표시합니다."),
]


class TradeEngine:
    """Use from_files() to construct a read-only catalog and index once per process."""

    def __init__(self, catalog, index, explainer):
        self._catalog = catalog
        self._catalog_hash = fingerprint(catalog)
        self._index = index
        self._explainer = explainer

    @classmethod
    def from_files(cls, catalog_path=DATA / "orca_items.json", knowledge_path=DATA / "knowledge.json", explainer=None):
        return cls(load_catalog(catalog_path), KnowledgeIndex(knowledge_path),
                   Explainer.configured() if explainer is None else explainer)

    def _lines(self, lines):
        totals = Counter()
        for item in lines:
            totals[item["item_id"]] += item["quantity"]
        result = []
        for key, qty in sorted(totals.items()):
            item = self._catalog.get(key)
            result.append({"item_id": key, "quantity": qty, "item": dict(item) if item else None})
        return result

    def analyze(self, payload):
        validate_request(payload)
        moment = timestamp(payload["evaluated_at"])
        give = self._lines(payload["proposal"]["give"])
        receive = self._lines(payload["proposal"]["receive"])
        validation = validate_trade(payload, give, receive, moment)
        comparison, topics = compare(give, receive, moment)
        if validation["preference_status"] != "none_provided":
            topics.add("personal_rule")
        retrieved, disagreements = self._index.search(topics, payload.get("context_query"))
        sources = {row["id"]: dict(row) for row in LOCAL_SOURCES}
        for key in retrieved:
            sources[key] = self._index.source(key)
        for line in give + receive:
            item = line["item"]
            if item is not None:
                key = item_source(line["item_id"])
                real = item["origin"] == "orca_games"
                sources[key] = source(
                    key, "item_catalog" if real else "synthetic",
                    f"{'Orca Games' if real else '합성 예시'} · {item['name_ja']}",
                    "아이템 관측 메타데이터입니다." if real else "테스트용으로 구성한 아이템입니다.",
                    item["source_url"], checked=item["source_observed_on"], locator=item["item_id"],
                    access="catalog_snapshot" if real else None,
                )
        evidence = {"sources": list(sources.values()), "retrieved_ids": retrieved,
                    "disagreements": [{"topic": row["topic"], "source_ids": list(row["source_ids"]),
                                       "message": row["message"]} for row in disagreements]}
        explanation = self._explainer.explain(validation, comparison, evidence, payload.get("explanation_mode", "template"))
        return {
            "validation": validation, "comparison": comparison, "evidence": evidence, "explanation": explanation,
            "meta": {"api_version": "1.0", "rules_version": VERSION, "catalog_sha256": self._catalog_hash,
                     "corpus_sha256": self._index.digest, "evaluated_at": payload["evaluated_at"],
                     "profile_origin": payload.get("profile_origin", "unknown")},
        }
