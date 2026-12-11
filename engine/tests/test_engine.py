import io
import json
import unittest
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

from exchange_engine import TradeEngine
from exchange_engine.catalog import DATA, ROOT, load_catalog, read_json
from exchange_engine.contract import InputError, SCHEMAS, timestamp, validate
from exchange_engine.evaluate import run_cases
from exchange_engine.explain import Explainer, select_with_openai
from exchange_engine.retrieval import KnowledgeIndex
from exchange_engine.server import Handler

DATASET = read_json(DATA / "evaluation_cases.json")


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = TradeEngine.from_files(DATA / "synthetic_eval_items.json", explainer=Explainer())
        cls.real_engine = TradeEngine.from_files(explainer=Explainer())

    def setUp(self):
        self.payload = deepcopy(DATASET["base"])

    def test_evaluation_fixtures(self):
        self.assertEqual({key: errors for key, errors in run_cases() if errors}, {})

    def test_real_catalog_and_source_integrity(self):
        catalog = load_catalog()
        self.assertEqual(len(catalog), 100)
        self.assertEqual(len({row["source_url"] for row in catalog.values()}), 100)
        self.assertEqual({row["wish_observed_on"] for row in catalog.values()}, {"2026-11-08"})
        self.assertTrue(all(row["origin"] == "orca_games" and row["tradeable"] is None for row in catalog.values()))
        result = self.real_engine.analyze(read_json(ROOT / "examples" / "real_trade.json"))
        validate(result, SCHEMAS["response"])
        self.assertEqual(result["meta"]["profile_origin"], "synthetic")
        self.assertEqual(result["validation"]["official_status"], "unknown")
        self.assertEqual(result["validation"]["preference_status"], "preference_mismatch")
        self.assertEqual(result["comparison"]["review_status"], "review")
        sources = {row["id"]: row for row in result["evidence"]["sources"]}
        self.assertEqual(sources["item:island_tree/00229"]["kind"], "item_catalog")
        self.assertTrue(sources["item:island_tree/00229"]["url"].endswith("/00229.html"))
        visible = result["validation"]["checks"] + result["comparison"]["signals"] + result["explanation"]["sections"]
        visible += result["evidence"]["disagreements"]
        self.assertTrue(all(set(row["source_ids"]) <= set(sources) for row in visible))

    def test_sale_status_follows_evaluation_day(self):
        from datetime import datetime
        from exchange_engine.comparison import sale_state
        item = load_catalog()["island_tree/00291"]  # snapshot says on_sale, period ends 2026-12-02
        self.assertEqual(item["sale_status"], "on_sale")
        self.assertEqual(sale_state(item, datetime.fromisoformat("2026-11-08T12:00:00+09:00")), "on_sale")
        self.assertEqual(sale_state(item, datetime.fromisoformat("2026-12-16T12:00:00+09:00")), "ended")

    def test_reported_tradeability_is_distinct_from_orca(self):
        payload = read_json(ROOT / "examples" / "real_trade.json")
        payload["user"]["tradeability"] = {"island_tree/00229": True}
        payload["counterparty"]["tradeability"] = {"island_background/00932": True}
        result = self.real_engine.analyze(payload)
        self.assertEqual(result["validation"]["official_status"], "passed_on_inputs")
        item = result["comparison"]["give"][0]["item"]
        self.assertIsNone(item["tradeable"])

    def test_deterministic_after_duplicate_row_reordering(self):
        self.payload["proposal"]["give"] = [
            {"item_id": "synthetic/sr-high", "quantity": 1},
            {"item_id": "synthetic/n-old", "quantity": 1},
            {"item_id": "synthetic/sr-high", "quantity": 1},
        ]
        before = self.engine.analyze(self.payload)
        lines = self.payload["proposal"]["give"]
        self.payload["proposal"]["give"] = lines[1:] + lines[:1]
        self.assertEqual(before, self.engine.analyze(self.payload))
        self.assertIsNone(before["comparison"]["wish_delta_user_minus_counterparty"])

    def test_awaiting_request_uses_an_absolute_time(self):
        evaluated = timestamp(self.payload["evaluated_at"])
        self.payload.update(request_state="awaiting_recipient",
                            requested_at=(evaluated - timedelta(hours=24) + timedelta(seconds=1)).isoformat())
        result = self.engine.analyze(self.payload)
        self.assertEqual(result["validation"]["official_status"], "passed_on_inputs")
        self.payload["requested_at"] = "2026-12-10T17:00:00Z"  # Same instant as evaluated_at
        self.assertEqual(self.engine.analyze(self.payload)["validation"]["official_status"], "passed_on_inputs")

    def test_user_value_is_not_coerced_or_inferred(self):
        self.payload["user"]["hom_level"] = "10"
        with self.assertRaisesRegex(InputError, "expected integer"):
            self.engine.analyze(self.payload)
        self.payload["user"]["hom_level"] = True
        with self.assertRaises(InputError):
            self.engine.analyze(self.payload)
        self.payload["user"]["hom_level"] = None
        self.payload["evaluated_at"] = "2026-12-11T02:00:00"
        with self.assertRaisesRegex(InputError, "timestamp"):
            self.engine.analyze(self.payload)
        self.payload["evaluated_at"] = "9999-12-31T23:59:59Z"
        with self.assertRaisesRegex(InputError, "timestamp"):
            self.engine.analyze(self.payload)

    def test_trade_quantity_is_measured_per_direction(self):
        self.payload["user"]["gp_balance"] = 89
        self.payload["proposal"]["give"][0]["quantity"] = 3
        result = self.engine.analyze(self.payload)
        checks = {row["id"]: row for row in result["validation"]["checks"]}
        self.assertEqual(checks["official.user.postage"]["details"]["required_gp"], 90)
        self.assertEqual(checks["official.counterparty.postage"]["details"]["required_gp"], 30)

    def test_my_rule_uses_counterparty_view_and_korean_day(self):
        profile = self.payload["counterparty"]
        profile["wishlist"] = ["synthetic/sr-high"]
        profile["rules"] = [
            {"id": "wishes", "kind": "wishlist_only", "strength": "required"},
            {"id": "sale", "kind": "received_sale_status", "strength": "required", "value": "on_sale"},
            {"id": "gap", "kind": "max_wish_gap", "strength": "required", "value": 500},
        ]
        self.payload["evaluated_at"] = "2026-12-10T16:00:00Z"
        self.assertEqual(self.engine.analyze(self.payload)["validation"]["preference_status"], "matched")
        profile["wishlist"] = ["synthetic/sr-close"]
        self.assertEqual(self.engine.analyze(self.payload)["validation"]["preference_status"], "required_mismatch")

    def test_japanese_search_and_disagreement_expansion(self):
        index = KnowledgeIndex()
        unique_ids, disagreements = index.search({"rarity_rate"}, "廃盤 バザール")
        self.assertIn("yahoo.bazaar", unique_ids)
        self.assertIn("note.volurk_ended", unique_ids)
        group = next(row for row in disagreements if row["topic"] == "rarity_rate")
        self.assertTrue({"note.volurk_rarity", "reddit.fixed_ratio"} <= set(group["source_ids"]))
        self.assertEqual(index.source("yahoo.bazaar")["access"], "indexed_text")

    def test_ai_has_fewshots_and_can_only_order_grounded_sections(self):
        self.payload["explanation_mode"] = "ai"
        self.payload["counterparty"]["rules"][0]["profile_text"] = "private profile phrase"
        self.payload["context_query"] = "private query phrase"

        def select(context):
            self.assertTrue(any(x["origin"] == "public_case_adaptation" for x in context["examples"]))
            self.assertTrue(context["evidence"])
            self.assertNotIn("private profile phrase", str(context))
            self.assertNotIn("private query phrase", str(context))
            return {"section_ids": [x["id"] for x in reversed(context["candidates"])
                                    if not x["id"].startswith("context_detail.")],
                    "next_action_id": next(iter(context["allowed_next_actions"]))}

        ai = TradeEngine.from_files(DATA / "synthetic_eval_items.json", explainer=Explainer(select, "test-model"))
        result = ai.analyze(self.payload)
        baseline = self.engine.analyze(self.payload)
        self.assertEqual(result["validation"], baseline["validation"])
        self.assertEqual(result["comparison"], baseline["comparison"])
        self.assertEqual(result["explanation"]["mode"], "ai")
        self.assertEqual(result["explanation"]["sections"], baseline["explanation"]["sections"][::-1])
        self.assertEqual(baseline["explanation"]["fallback_reason"], "model_not_configured")

    def test_ai_can_add_a_cited_retrieved_viewpoint(self):
        self.payload["explanation_mode"] = "ai"

        def select(context):
            detail = next(row for row in context["candidates"] if row["id"].startswith("context_detail."))
            return {"section_ids": [*context["required_section_ids"], detail["id"]],
                    "next_action_id": next(iter(context["allowed_next_actions"]))}

        engine = TradeEngine.from_files(DATA / "synthetic_eval_items.json", explainer=Explainer(select, "test"))
        result = engine.analyze(self.payload)
        self.assertEqual(result["explanation"]["mode"], "ai")
        detail = result["explanation"]["sections"][-1]
        self.assertTrue(set(detail["source_ids"]) <= set(result["evidence"]["retrieved_ids"]))
        validate(result, SCHEMAS["response"])

    def test_invalid_or_unavailable_model_falls_back(self):
        self.payload["explanation_mode"] = "ai"

        def unavailable(_context):
            raise URLError("offline")

        for selector, reason in [
            (lambda _: {"section_ids": ["hallucinated"], "next_action_id": "accept"}, "model_output_rejected"),
            (lambda _: {"section_ids": [{}], "next_action_id": None}, "model_output_rejected"),
            (unavailable, "model_unavailable"),
        ]:
            engine = TradeEngine.from_files(DATA / "synthetic_eval_items.json", explainer=Explainer(selector, "test"))
            result = engine.analyze(self.payload)
            self.assertEqual(result["explanation"]["fallback_reason"], reason)

    def test_openai_transport_contract(self):
        body = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": '{"section_ids":["official"],"next_action_id":"verify_game"}'}]}]}
        with patch("exchange_engine.explain.urlopen", return_value=io.BytesIO(json.dumps(body).encode())) as send:
            result = select_with_openai("test-token", "test-model", {"examples": [], "evidence": []})
        request = send.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertTrue(json.loads(request.data)["text"]["format"]["strict"])
        self.assertEqual(result["next_action_id"], "verify_game")


class MemorySocket:
    def __init__(self, request):
        self.input = io.BytesIO(request)
        self.sent = bytearray()

    def settimeout(self, _timeout):
        pass

    def makefile(self, _mode, _size):
        return self.input

    def sendall(self, data):
        self.sent.extend(data)


class HttpContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = TradeEngine.from_files(explainer=Explainer())

    def request(self, start, body=b"", content_type="application/json", length=None):
        sock = MemorySocket(
            f"{start} HTTP/1.1\r\nHost: localhost\r\nContent-Type: {content_type}\r\n"
            f"Content-Length: {len(body) if length is None else length}\r\n\r\n".encode() + body)
        Handler(sock, ("127.0.0.1", 12345), SimpleNamespace(engine=self.engine))
        headers, data = bytes(sock.sent).split(b"\r\n\r\n", 1)
        return int(headers.split(b" ")[1]), json.loads(data)

    def test_post_and_get_schema(self):
        request = read_json(ROOT / "examples" / "real_trade.json")
        status, result = self.request("POST /v1/analyze", json.dumps(request).encode())
        self.assertEqual(status, 200)
        self.assertEqual(result, self.engine.analyze(request))
        self.assertEqual(self.request("GET /v1/schema/response"), (200, SCHEMAS["response"]))

    def test_http_invalid_json_and_unknown_fields(self):
        for body in (b'{}', b'{"x": NaN}', b'{"x":1,"x":2}', b'\xff'):
            status, result = self.request("POST /v1/analyze", body)
            self.assertEqual(status, 400)
            validate(result, SCHEMAS["error"])

    def test_limits_and_routing(self):
        self.assertEqual(self.request("POST /v1/analyze", b"{}", content_type="text/plain")[0], 415)
        self.assertEqual(self.request("POST /v1/analyze", length=65537)[0], 413)
        self.assertEqual(self.request("POST /missing", b"{}")[0], 404)
        self.assertEqual(self.request("GET /health"), (200, {"status": "ok"}))


if __name__ == "__main__":
    unittest.main()
