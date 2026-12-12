"""Browser-session scoped explicit preference feedback (MVP, memory only)."""
from collections import OrderedDict, Counter
from copy import deepcopy
import hashlib
import json
import secrets
import threading
import time

COOKIE = "livly_preference_session"
TTL = 6 * 3600
MAX_SESSIONS = 256
MAX_OBSERVATIONS = 200
MAX_ANALYSES = 8          # server-side copies of this session's latest analyses, for result recording


class PreferenceSessions:
    def __init__(self, service):
        self.model = getattr(service.analyzer, "personalizer", None)
        self.enabled = self.model is not None
        self.sessions = OrderedDict()
        self.lock = threading.RLock()

    def _session(self, sid):
        now = time.monotonic()
        for key in list(self.sessions):
            if now - self.sessions[key]["last"] > TTL:
                del self.sessions[key]
        if not sid or sid not in self.sessions:
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = {"last": now, "states": {}, "latest": None, "seen": {}, "analyses": OrderedDict()}
        session = self.sessions[sid]
        session["last"] = now
        self.sessions.move_to_end(sid)
        while len(self.sessions) > MAX_SESSIONS:
            # Anonymous visits create sessions too. Drop the oldest session that holds no
            # feedback first, so a burst of cookie-less requests cannot wipe someone's state.
            victim = next((key for key, value in self.sessions.items() if key != sid
                           and not any(state.seen for state in value["states"].values())), None)
            if victim is None:
                victim = next(key for key in self.sessions if key != sid)
            del self.sessions[victim]
        return sid, session

    def analysis_for(self, sid, trade_id):
        """The analysis this server produced for this browser session, if still held."""
        with self.lock:
            session = self.sessions.get(sid) if sid else None
            return deepcopy(session["analyses"].get(trade_id)) if session else None

    @staticmethod
    def _proposal_key(request):
        # Directional, quantity-normalized identity; repeated analysis IDs do not bypass deduplication.
        p = request["engine_request"]["proposal"]
        normalized = {}
        for side in ("give", "receive"):
            counts = Counter()
            for line in p[side]:
                counts[line["item_id"]] += line["quantity"]
            normalized[side] = sorted(counts.items())
        return hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()

    def _state(self, sid, session, simulated):
        from ml.personalization import PreferenceState
        if simulated not in session["states"]:
            session["states"][simulated] = PreferenceState(
                scope_id=sid + (":demo" if simulated else ":reported"), actor="user",
                is_simulated=simulated)
            session["seen"][simulated] = set()
        return session["states"][simulated]

    def _view(self, state, latest, *, updated=False, message=None):
        result = self.model.analyze_personalized(latest["request"], state, scope_id=state.scope_id)
        snap = result["personalization"]
        return {"token":latest["token"], "actor":"user", "is_simulated":state.is_simulated,
                "observations":snap["observations"], "weights":snap["weights"],
                "assessment":result["analysis"]["assessment"],
                "eligible":latest["eligible"], "updated":updated,
                "message":message or latest["message"]}

    def attach(self, sid, view):
        if not self.enabled:
            return sid, None
        with self.lock:
            sid, sess = self._session(sid)
            req = deepcopy(view["trade_request"])
            origin = req["engine_request"].get("profile_origin")
            simulated = origin != "user_reported"
            eligible = view["official"]["status"] == "passed_on_inputs" and not view["analysis"]["rule_conflicts"]
            latest = {"token":secrets.token_urlsafe(24), "request":req, "simulated":simulated,
                      "eligible":eligible, "key":self._proposal_key(req),
                      "message": "본인의 명시적인 선호만 기록해요." if eligible else
                                 "공식 조건이 미확인되었거나 필수 조건에 어긋나므로 선호 학습에서는 제외해요."}
            sess["latest"] = latest
            sess["analyses"][req["trade_id"]] = deepcopy(view["analysis"])
            sess["analyses"].move_to_end(req["trade_id"])
            while len(sess["analyses"]) > MAX_ANALYSES:
                sess["analyses"].popitem(last=False)
            state = self._state(sid,sess,simulated)
            return sid, self._view(state,latest)

    def feedback(self, sid, token, decision):
        if not self.enabled:
            raise ValueError("개인화 모델이 연결되지 않았어요.")
        if decision not in ("accept", "reject", "reset"):
            raise ValueError("지원하지 않는 선호 입력입니다.")
        with self.lock:
            if not sid or sid not in self.sessions:
                raise ValueError("분석을 다시 실행해 주세요.")
            sid, sess = self._session(sid)
            latest = sess["latest"]
            if not latest or token != latest["token"]:
                raise ValueError("이전 분석입니다. 현재 교환을 다시 분석해 주세요.")
            simulated = latest["simulated"]
            state = self._state(sid,sess,simulated)
            if decision == "reset":
                del sess["states"][simulated]
                state = self._state(sid,sess,simulated)
                return self._view(state,latest,message="이 모드의 교환 성향을 초기화했어요.")
            if not latest["eligible"]:
                return self._view(state,latest,message=latest["message"])
            if latest["key"] in sess["seen"][simulated]:
                return self._view(state,latest,message="같은 교환 구성의 선호는 이미 기록했어요.")
            if len(state.seen) >= MAX_OBSERVATIONS:
                return self._view(state,latest,message="이번 세션의 기록 한도에 도달했어요. 초기화 후 다시 시작할 수 있어요.")
            changed = self.model.observe(latest["request"],state,scope_id=state.scope_id,
                                         actor="user",is_simulated=simulated,decision=decision)
            if changed:
                sess["seen"][simulated].add(latest["key"])
            return self._view(state,latest,updated=changed,message="교환 성향 가중치를 갱신했어요." if changed else "이번 판단은 학습에 반영하지 않았어요.")
