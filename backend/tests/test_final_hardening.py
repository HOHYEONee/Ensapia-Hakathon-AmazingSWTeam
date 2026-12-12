"""Trust-boundary and input-handling fixes made for the public demo (2026-12-13)."""
import copy
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend import preferences as prefs
from backend.analyzers import ModelAnalyzer
from backend.app import MAX_BODY, create_app
from backend.presets import PRESETS, build_request
from backend.tests import fake_model
from contracts import ContractError

BY_ID = {p["id"]: p for p in PRESETS}


class Personalizer:
    """Smallest object ModelAnalyzer treats as a personalising model."""

    def analyze(self, trade_request):
        return fake_model.analyze(trade_request)

    def analyze_personalized(self, trade_request, state, *, scope_id):
        return {"analysis": fake_model.analyze(trade_request), "personalization": state.snapshot()}

    def observe(self, trade_request, state, *, scope_id, actor, is_simulated, decision):
        rows = {p: {"accept": 0.8 if p == "P1" else 0.4, "reject": 0.2 if p == "P1" else 0.6, "abstain": 0.0}
                for p in fake_model.PERSONAS}
        return state.observe(scope_id=scope_id, actor=actor, is_simulated=is_simulated,
                             trade_id=trade_request["trade_id"], decision=decision, rows=rows)


def model_app():
    return create_app(analyzer=ModelAnalyzer("fake", Personalizer().analyze))


def post_result(client, view, result="completed", analysis=None):
    return client.post("/api/results", json={
        "trade_result": {"trade_id": view["analysis"]["trade_id"], "result": result, "is_simulated": True,
                         "previous_suitability_score": view["analysis"]["suitability_score"]},
        "trade_analysis": analysis or view["analysis"], "trade_request": view["trade_request"]})


class ResultHistoryIsPerSession(unittest.TestCase):
    def test_same_trade_id_from_another_browser_sees_only_its_own_records(self):
        app = create_app()
        request = build_request(BY_ID["similar"])
        with TestClient(app) as a, TestClient(app) as b:
            view_a = a.post("/api/analyze", json=request).json()
            self.assertEqual(len(post_result(a, view_a).json()["history"]), 1)
            self.assertEqual(len(post_result(a, view_a, "rejected").json()["history"]), 2)
            view_b = b.post("/api/analyze", json=request).json()     # same client-chosen trade ID
            body = post_result(b, view_b, "cancelled").json()
            self.assertEqual([e["trade_result"]["result"] for e in body["history"]], ["cancelled"])
            self.assertEqual(len(app.state.recorder.history(request["trade_id"])), 3)   # the server log is intact

    def test_a_client_without_a_session_gets_one_and_no_foreign_history(self):
        app = create_app()
        request = build_request(BY_ID["similar"])
        with TestClient(app) as a, TestClient(app) as stranger:
            view = a.post("/api/analyze", json=request).json()
            post_result(a, view)
            response = post_result(stranger, view)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.json()["history"]), 1)
            self.assertIn(prefs.COOKIE, response.cookies)

    def test_reaction_uses_the_analysis_the_server_produced(self):
        app = model_app()                         # favorable, score 90; sessions exist as in the release
        with TestClient(app) as client:
            view = client.post("/api/analyze", json=build_request(BY_ID["similar"])).json()
            forged = copy.deepcopy(view["analysis"])
            forged.update(assessment="unfavorable", suitability_score=90)
            body = post_result(client, view, analysis=forged).json()
            self.assertEqual(body["receipt"]["analysis_source"], "server_session")
            honest = post_result(client, view).json()
            self.assertEqual(body["character"]["lines"], honest["character"]["lines"])
            self.assertEqual(app.state.recorder.events[-2]["trade_analysis"]["assessment"], "favorable")

    def test_without_a_server_copy_the_client_analysis_is_validated_not_trusted_blindly(self):
        app = create_app(analyzer=ModelAnalyzer("fake", fake_model.analyze))   # no personaliser: no session copy
        with TestClient(app) as client:
            view = client.post("/api/analyze", json=build_request(BY_ID["similar"])).json()
            self.assertEqual(post_result(client, view).json()["receipt"]["analysis_source"], "client_supplied")
            forged = copy.deepcopy(view["analysis"]); forged["trade_id"] = "someone-else"
            self.assertEqual(post_result(client, view, analysis=forged).status_code, 422)


class SessionEviction(unittest.TestCase):
    def test_anonymous_bursts_do_not_evict_a_session_with_feedback(self):
        app = model_app()
        request = build_request(BY_ID["similar"])
        with mock.patch.object(prefs, "MAX_SESSIONS", 8), TestClient(app) as user:
            p = user.post("/api/analyze", json=request).json()["personalization"]
            self.assertTrue(user.post("/api/preferences", json={"token": p["token"], "decision": "accept"}).json()["updated"])
            for _ in range(40):                      # cookie-less visitors
                with TestClient(app) as anonymous:
                    self.assertEqual(anonymous.post("/api/analyze", json=request).status_code, 200)
            again = user.post("/api/analyze", json=request).json()["personalization"]
            self.assertEqual(again["observations"], 1)

    def test_the_table_stays_bounded_when_every_session_has_feedback(self):
        app = model_app()
        request = build_request(BY_ID["similar"])
        with mock.patch.object(prefs, "MAX_SESSIONS", 4):
            clients = [TestClient(app) for _ in range(7)]
            for client in clients:
                p = client.post("/api/analyze", json=request).json()["personalization"]
                client.post("/api/preferences", json={"token": p["token"], "decision": "accept"})
            first = clients[0].post("/api/analyze", json=request).json()["personalization"]
            last = clients[-1].post("/api/analyze", json=request).json()["personalization"]
            self.assertEqual((first["observations"], last["observations"]), (0, 1))


class InputHandling(unittest.TestCase):
    def test_analyzer_contract_error_is_a_422_with_its_reason(self):
        def reject(_):
            raise ContractError("evaluated_at: 평가 시각이 아이템 데이터 기준일보다 앞서요.")
        with TestClient(create_app(analyzer=ModelAnalyzer("fake", reject))) as client:
            response = client.post("/api/analyze", json=build_request(BY_ID["similar"]))
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["error"], "contract")
            self.assertIn("evaluated_at", response.json()["detail"])

    def test_analyzer_crash_is_still_a_502(self):
        def crash(_):
            raise RuntimeError("boom")
        with TestClient(create_app(analyzer=ModelAnalyzer("fake", crash))) as client:
            response = client.post("/api/analyze", json=build_request(BY_ID["similar"]))
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("boom", response.text)

    def test_oversized_body_is_rejected_before_parsing(self):
        with TestClient(create_app()) as client:
            response = client.post("/api/analyze", content=b"{" + b" " * (MAX_BODY + 1) + b"}",
                                   headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 413)
            self.assertEqual(response.json()["error"], "too_large")


class ResponseHeaders(unittest.TestCase):
    def test_security_and_cache_headers(self):
        with TestClient(create_app()) as client:
            page, api = client.get("/"), client.get("/api/meta")
            frame = client.get("/mascot/assets/frames/neutral.png")
            for response in (page, api, frame):
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                self.assertEqual(response.headers["x-frame-options"], "DENY")
            self.assertIn("script-src 'self'", page.headers["content-security-policy"])
            self.assertEqual(page.headers["cache-control"], "no-cache")
            self.assertEqual(client.get("/app.js").headers["cache-control"], "no-cache")
            self.assertEqual(api.headers["cache-control"], "no-store")
            self.assertEqual(frame.status_code, 200)
            self.assertEqual(frame.headers["cache-control"], "public, max-age=86400")

    def test_meta_names_the_model_only_when_one_is_connected(self):
        with TestClient(create_app()) as client:
            self.assertIsNone(client.get("/api/meta").json()["model"])
        with TestClient(model_app()) as client:
            self.assertEqual(set(client.get("/api/meta").json()["model"]), {"name", "version"})


if __name__ == "__main__":
    unittest.main()
