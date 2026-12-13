"""Game-native trade flow (general mode) and its inspector (technical demo mode).

General mode    /api/game/*   pick a partner, pick items, hear the buddy, decide.
Technical mode  /api/tech/*   the same analysis, opened up: profile, wishlist match,
                              my-rule reading, checks, model output, weights, line choice.

Both read one record per proposal, produced by one call of the existing pipeline
(TradeBuilder -> TradeService.analyze -> PreferenceSessions). The general responses are
built from an explicit whitelist: no score, weight, probability or persona leaves through
/api/game/*.
"""
from collections import OrderedDict
from datetime import datetime, timezone
import secrets
import threading
import time

from fastapi import Body, HTTPException, Request, Response

from . import companion, myrules
from .catalog import display_name
from .preferences import COOKIE, PreferenceSessions, TTL
from .profiles import ProfileError, TradeBuilder

MAX_SESSIONS = 128
MAX_TRADES = 6            # full records kept per browser session (for the technical mode)
MAX_LOG = 60
OUTCOMES = ("completed", "rejected", "expired", "cancelled", "accepted")
LIMITS = [
    "프로필은 시연용 합성 프로필입니다. 실제 게임 이용자 데이터가 아니며 게임 서버와 연동되어 있지 않습니다.",
    "모델 출력은 가상 교환 성향 8종의 합성 판단을 학습한 결과입니다. 실제 상대의 수락 확률이 아닙니다.",
    "성향 가중치는 이 브라우저 세션의 명시적 응답만 반영합니다. 검증된 성향 진단이 아닙니다.",
    "마이룰은 규칙 기반으로 해석합니다. 해석하지 못한 문장은 미확인으로 남기고 적용하지 않습니다.",
]


class GameSessions:
    def __init__(self):
        self.sessions = OrderedDict()
        self.lock = threading.RLock()

    def _expire(self):
        now = time.monotonic()
        for key in [k for k, v in self.sessions.items() if now - v["last"] > TTL]:
            del self.sessions[key]
        return now

    def open(self, sid):
        """The session for this browser, created when missing."""
        with self.lock:
            now = self._expire()
            if not sid:
                sid = secrets.token_urlsafe(32)
            if sid not in self.sessions:
                self.sessions[sid] = {"trades": OrderedDict(), "latest": None, "told_unparsed": set(),
                                      "feedback": [], "answered": set(), "asked": False,
                                      "sends_since_ask": 0, "personalization": None}
            session = self.sessions[sid]
            session["last"] = now
            self.sessions.move_to_end(sid)
            while len(self.sessions) > MAX_SESSIONS:
                self.sessions.popitem(last=False)
            return sid, session

    def find(self, sid):
        with self.lock:
            self._expire()
            session = self.sessions.get(sid) if sid else None
            if session:
                session["last"] = time.monotonic()
            return session


def _now():
    return datetime.now(timezone.utc).isoformat()


def register(app, service, preferences, recorder, set_cookie, provider=None):
    builder = TradeBuilder(service.items, provider)
    games = GameSessions()
    app.state.trade_builder, app.state.games = builder, games
    source = builder.provider.source

    # ---- views for the general screen --------------------------------------
    def tile(item_id, **extra):
        item = service.items[item_id]
        return {"item_id": item_id, "name": display_name(item), "rarity": item.get("rarity"),
                "category": item.get("normalized_category"), "category_key": item.get("category_key"), **extra}

    def inventory_tiles(profile, wanted):
        return [tile(item_id, quantity=quantity, tradeable=profile["tradeability"][item_id],
                     wished=item_id in wanted)
                for item_id, quantity in profile["inventory"].items()]

    def wishlist_view(profile, held):
        resolved = profile["wishlist"]
        return {"known": resolved["known"],
                "items": [tile(item_id, held=item_id in held) for item_id in resolved["item_ids"] or []],
                "unresolved": [{"name": e["name"], "status": e["status"]} for e in resolved["entries"]
                               if e["status"] != "matched"]}

    def partner_card(partner, viewer):
        raw, friends = partner["raw"], builder.are_friends(viewer, partner)
        return {"user_id": partner["user_id"], "nickname": partner["nickname"], "avatar": raw.get("avatar"),
                "hom_level": raw.get("hom_level"), "is_friend": friends,
                "has_myrule": bool((raw.get("myrule_text") or "").strip()),
                "wishlist_count": len(partner["wishlist"]["entries"])}

    def general_companion(line):
        return {k: line[k] for k in ("name", "mood", "base", "play", "lines", "topic") if k in line}

    def record_for(request, trade_id):
        session = games.find(request.cookies.get(COOKIE))
        record = session["trades"].get(trade_id) if session and isinstance(trade_id, str) else None
        if record is None:
            raise HTTPException(409, "앗, 그사이 아이템이 바뀌었어요. 다시 골라 주세요.")
        return session, record

    def log(record, kind, line, **extra):
        record["events"].append({"kind": kind, "at": _now(), "lines": line["lines"], "mood": line["mood"],
                                 "topic": line.get("topic"), **extra})
        del record["events"][:-MAX_LOG]

    # ---- general mode ------------------------------------------------------
    @app.get("/api/game/bootstrap")
    def bootstrap():
        viewer = builder.viewer()
        raw = viewer["raw"]
        return {"notice": builder.provider.notice,
                "source": {"kind": source.get("kind"), "label": source.get("label"),
                           "connected_to_game": bool(source.get("connected_to_game"))},
                "character": {"name": companion.character.CONFIG["name"], "lines": companion.static_lines()},
                "me": {"user_id": viewer["user_id"], "nickname": viewer["nickname"], "avatar": raw.get("avatar"),
                       "hom_level": raw.get("hom_level"), "gp_balance": raw.get("gp_balance"),
                       "inventory": inventory_tiles(viewer, set()),
                       "wishlist": wishlist_view(viewer, set())},
                "partners": [partner_card(p, viewer) for p in builder.partners()],
                "modes": {"general": "/", "tech": "/tech", "classic": "/classic"}}

    @app.get("/api/game/partners/{partner_id}")
    def partner_detail(partner_id: str):
        viewer = builder.viewer()
        try:
            partner = builder.loaded(partner_id)
        except ProfileError as exc:
            raise HTTPException(404, str(exc)) from None
        if partner["user_id"] == viewer["user_id"]:
            raise HTTPException(404, "교환 상대를 골라 주세요.")
        theirs = set(partner["wishlist"]["item_ids"] or ())
        mine = set(viewer["wishlist"]["item_ids"] or ())
        parsed = partner["myrule"]
        card = partner_card(partner, viewer)
        card.update(
            myrule={"provided": parsed["status"] != "not_provided", "text": partner["raw"].get("myrule_text") or "",
                    "clauses": [{"text": c["text"], "rule_ids": c["rule_ids"],
                                 "understood": c["status"] not in ("unparsed", "partial")} for c in parsed["clauses"]]},
            wishlist=wishlist_view(partner, set(viewer["inventory"])),
            inventory=inventory_tiles(partner, mine))
        return {"partner": card, "my_inventory": inventory_tiles(viewer, theirs),
                "companion": general_companion(companion.partner_intro(partner, viewer, card["is_friend"])),
                "notice": builder.provider.notice}

    @app.post("/api/game/advice")
    def advice(request: Request, response: Response, payload: dict = Body(...)):
        try:
            trade_request, extensions, partner, viewer = builder.build(
                payload.get("partner_id"), payload.get("give"), payload.get("receive"))
        except ProfileError as exc:
            raise HTTPException(422, str(exc)) from None
        view = service.analyze(trade_request, extensions)
        sid, personal = request.cookies.get(COOKIE), None
        if preferences.enabled:
            sid, personal = preferences.attach(sid, view)
        sid, session = games.open(sid)
        set_cookie(request, response, sid)
        key = PreferenceSessions._proposal_key(trade_request)
        told = partner["user_id"] in session["told_unparsed"]
        spoken, trace = companion.advise(view, partner, viewer, service.items, seed=f"{partner['user_id']}|{key}",
                                         personalization=personal, feedback=session["feedback"], told_unparsed=told,
                                         personas=service.personas)
        if trace["said_unparsed"]:
            session["told_unparsed"].add(partner["user_id"])
        if personal:
            session["personalization"] = personal
        trade_id = trade_request["trade_id"]
        record = {"trade_id": trade_id, "at": _now(), "status": "draft", "key": key,
                  "partner_id": partner["user_id"], "extensions": extensions, "view": view,
                  "personalization": personal, "personalization_after": None, "spoken": spoken, "trace": trace,
                  "ask": {"asked": False, "reason": "아직 신청을 보내지 않았습니다.", "answer": None}, "events": []}
        log(record, "advice", spoken)
        session["trades"][trade_id] = record
        session["latest"] = trade_id
        while len(session["trades"]) > MAX_TRADES:
            session["trades"].popitem(last=False)
        return {"trade_id": trade_id, "partner_id": partner["user_id"], "status": "draft",
                "can_send": trace["can_send"],
                "companion": {**general_companion(spoken), "tone": spoken["tone"], "more": spoken["more"],
                              "highlight_rules": spoken["highlight_rules"]}}

    def record_result(sid, record, result):
        view = record["view"]
        trade_result = {"trade_id": record["trade_id"],
                        "previous_suitability_score": view["analysis"]["suitability_score"], "result": result,
                        "is_simulated": view["trade_request"]["engine_request"].get("profile_origin") == "synthetic"}
        service.validate_result(trade_result, view["analysis"])
        return recorder.record(trade_result, view["analysis"], view["trade_request"], owner=sid)

    @app.post("/api/game/send")
    def send(request: Request, payload: dict = Body(...)):
        session, record = record_for(request, payload.get("trade_id"))
        if session["latest"] != record["trade_id"] or record["status"] != "draft":
            raise HTTPException(409, "앗, 그사이 아이템이 바뀌었어요. 다시 골라 주세요.")
        if not record["trace"]["can_send"]:
            raise HTTPException(409, "지금은 이 교환을 신청할 수 없어요.")
        partner = builder.loaded(record["partner_id"])
        record_result(request.cookies.get(COOKIE), record, "pending")
        record["status"] = "sent"
        line = companion.sent_line(record["view"], partner["nickname"])
        log(record, "sent", line)
        personal = record["personalization"]
        answers = sum(1 for f in session["feedback"] if f["answer"] in companion.ANSWER_DECISION)
        ask, reason = companion.ask_policy(
            eligible=bool(personal and personal["eligible"]), enabled=preferences.enabled,
            already_answered=record["key"] in session["answered"], answers=answers,
            sends_since_ask=session["sends_since_ask"], asked_before=session["asked"])
        record["ask"] = {"asked": ask, "reason": reason, "answer": None}
        question = None
        if ask:
            session["asked"], session["sends_since_ask"] = True, 0
            question = companion.ask_line(record["key"])
            log(record, "ask", question)
        else:
            session["sends_since_ask"] += 1
        return {"trade_id": record["trade_id"], "status": "sent", "companion": general_companion(line),
                "ask": question and {**general_companion(question), "options": question["options"]}}

    @app.post("/api/game/preference")
    def preference(request: Request, payload: dict = Body(...)):
        session, record = record_for(request, payload.get("trade_id"))
        answer = payload.get("answer")
        if answer not in dict(companion.ASK_OPTIONS):
            raise HTTPException(422, "지원하지 않는 응답이에요.")
        if not record["ask"]["asked"] or record["ask"]["answer"] is not None:
            raise HTTPException(409, "지금은 답을 받을 수 있는 질문이 없어요.")
        record["ask"]["answer"] = answer
        decision = companion.ANSWER_DECISION.get(answer)
        entry = {"trade_id": record["trade_id"], "at": _now(), "answer": answer, "decision": decision,
                 "updated": False, "note": "‘아직 잘 모르겠어요’는 학습하지 않습니다." if decision is None else None,
                 "weights_before": (record["personalization"] or {}).get("weights"), "weights_after": None,
                 "observations": (record["personalization"] or {}).get("observations")}
        line = companion.answer_line(answer, False)
        if decision is not None:
            try:
                after = preferences.feedback(request.cookies.get(COOKIE), record["personalization"]["token"], decision)
            except ValueError as exc:      # another analysis replaced this one (e.g. from the technical mode tab)
                entry["note"] = str(exc)
                line = companion.stale_answer_line()
            else:
                entry.update(updated=after["updated"], weights_after=after["weights"],
                             observations=after["observations"], note=after["message"])
                record["personalization_after"] = after
                session["personalization"] = after
                session["answered"].add(record["key"])
                line = companion.answer_line(answer, after["updated"])
        session["feedback"].append(entry)
        del session["feedback"][:-MAX_LOG]
        log(record, "answer", line, answer=answer, learned=entry["updated"])
        return {"trade_id": record["trade_id"], "answer": answer, "learned": entry["updated"],
                "companion": general_companion(line)}

    @app.post("/api/game/result")
    def result(request: Request, payload: dict = Body(...)):
        session, record = record_for(request, payload.get("trade_id"))
        outcome = payload.get("result")
        if outcome not in OUTCOMES:
            raise HTTPException(422, "지원하지 않는 결과예요.")
        if record["status"] not in ("sent", "accepted"):
            raise HTTPException(409, "신청을 보낸 교환만 결과를 남길 수 있어요.")
        partner = builder.loaded(record["partner_id"])
        record_result(request.cookies.get(COOKIE), record, outcome)
        record["status"] = outcome
        line = companion.result_line(outcome, record["view"], partner["nickname"])
        log(record, "result", line, result=outcome, trace=line["trace"])
        return {"trade_id": record["trade_id"], "status": outcome, "companion": general_companion(line)}

    # ---- technical demo mode -----------------------------------------------
    def summary(record):
        view = record["view"]
        partner = builder.loaded(record["partner_id"])
        names = lambda rows: [f"{r['name']} ×{r['quantity']}" for r in rows]
        return {"trade_id": record["trade_id"], "at": record["at"], "status": record["status"],
                "partner": partner["nickname"], "give": names(view["comparison"]["give"]),
                "receive": names(view["comparison"]["receive"]), "topic": record["trace"]["chosen"]}

    @app.get("/api/tech/trace")
    def trace(request: Request, trade_id: str = None):
        sid = request.cookies.get(COOKIE)
        session = games.find(sid)
        base = {"limits": LIMITS, "mode": service.mode, "model": getattr(service.analyzer, "model", None),
                "source": source, "notice": builder.provider.notice,
                "personalization_enabled": preferences.enabled}
        if not session or not session["trades"]:
            return {**base, "available": False, "trades": [], "trade": None}
        record = session["trades"].get(trade_id or session["latest"]) or session["trades"][session["latest"]]
        view, partner, viewer = record["view"], builder.loaded(record["partner_id"]), builder.viewer()
        detail = {
            **summary(record),
            "profile": {"partner_raw": partner["raw"], "viewer_raw": viewer["raw"],
                        "are_friends": view["trade_request"]["engine_request"]["are_friends"]},
            "wishlist": {"partner": partner["wishlist"], "viewer": viewer["wishlist"]},
            "myrule": partner["myrule"], "extensions": record["extensions"],
            "trade_request": view["trade_request"], "analysis": view["analysis"],
            "official": view["official"], "personal": view["personal"],
            "signals": view["comparison"]["signals"], "perspectives": view["perspectives"],
            "model_view": view["model_view"],
            "personalization": {"at_analysis": record["personalization"], "after_answer": record["personalization_after"],
                                "current": session["personalization"], "ask": record["ask"],
                                "history": session["feedback"]},
            "companion": {"spoken": record["spoken"], "trace": record["trace"], "events": record["events"]},
            "results": recorder.history(record["trade_id"], owner=sid)}
        return {**base, "available": True, "trade": detail,
                "trades": [summary(r) for r in reversed(session["trades"].values())]}

    @app.post("/api/tech/myrule")
    def read_myrule(payload: dict = Body(...)):
        text = payload.get("text")
        if text is not None and not isinstance(text, str):
            raise HTTPException(422, "text must be a string or null")
        return myrules.parse(text, service.items)

    @app.get("/api/tech/profiles")
    def profiles():
        viewer = builder.viewer()
        rows = []
        for profile in [viewer, *builder.partners()]:
            rows.append({"raw": profile["raw"], "wishlist": profile["wishlist"], "myrule": profile["myrule"],
                         "is_viewer": profile["user_id"] == viewer["user_id"]})
        def names(lines):       # "이름 ×2": a bundle is not legible without its quantities
            return [display_name(service.items[x["item_id"]]) + (f" ×{x['quantity']}" if x["quantity"] > 1 else "")
                    for x in lines]

        scenarios = [{**s, "partner": builder.loaded(s["partner_id"])["nickname"],
                      "give_names": names(s["give"]), "receive_names": names(s["receive"])}
                     for s in getattr(builder.provider, "scenarios", [])]
        return {"source": source, "notice": builder.provider.notice, "profiles": rows, "scenarios": scenarios,
                "provider_env": "LIVLY_PROFILE_PROVIDER"}
