"""Q6 -> Q3/Q5 hand-off for trade outcomes (TradeResult v1.1).

The web service only records the event and forwards it. Personalization weights, model
training and weight updates belong to Q5 and are not implemented here.

To connect the real personalization module, no code change:

    LIVLY_RESULT_SINK=package.module:callable      # callable(event: dict) -> None

event = {"trade_result": TradeResult, "trade_analysis": TradeAnalysis,
         "trade_request": TradeRequest | None, "recorded_at": ISO-8601, "origin": "user_reported" | "demo_simulated"}
"""
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import threading

ENV = "LIVLY_RESULT_SINK"
LOG_ENV = "LIVLY_RESULT_LOG"
MAX_MEMORY = 500


class ResultRecorder:
    def __init__(self, sink=None, log_path=None):
        target = os.environ.get(ENV, "").strip()
        if sink is None and target:
            module_name, _, attr = target.partition(":")
            sink = getattr(importlib.import_module(module_name), attr)
        self.sink = sink
        self.sink_name = target or (getattr(sink, "__name__", "injected") if sink else None)
        log_path = log_path or os.environ.get(LOG_ENV)
        self.log_path = Path(log_path) if log_path else None
        self.events = []
        self._owners = []         # parallel to events; never forwarded or logged
        self._lock = threading.Lock()

    @staticmethod
    def _owner_key(owner):
        return None if owner is None else hashlib.sha256(str(owner).encode("utf-8")).hexdigest()

    def record(self, trade_result, trade_analysis, trade_request=None, owner=None):
        event = {"trade_result": trade_result, "trade_analysis": trade_analysis,
                 "trade_request": trade_request,
                 "recorded_at": datetime.now(timezone.utc).isoformat(),
                 # is_simulated separates demo events from what a real user reported
                 "origin": "demo_simulated" if trade_result["is_simulated"] else "user_reported"}
        with self._lock:
            self.events.append(event)
            self._owners.append(self._owner_key(owner))
            del self.events[:-MAX_MEMORY]
            del self._owners[:-MAX_MEMORY]
            if self.log_path:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        forwarded = False
        if self.sink:
            self.sink(event)
            forwarded = True
        return {"origin": event["origin"], "recorded_at": event["recorded_at"],
                "forwarded_to_personalization": forwarded,
                "personalization_note": ("개인화 모듈로 전달했습니다." if forwarded else
                                         "교환 결과는 기록만 해요. 성향 학습은 별도의 본인 선호 입력으로 진행해요.")}

    def history(self, trade_id=None, owner=None):
        """With `owner`, only that browser session's records are returned (a trade ID is
        chosen by the client, so it must never be enough to read someone else's history)."""
        key = self._owner_key(owner)
        with self._lock:
            rows = [e for e, who in zip(self.events, self._owners)
                    if (trade_id is None or e["trade_result"]["trade_id"] == trade_id)
                    and (owner is None or who == key)]
        return [{"trade_result": e["trade_result"], "recorded_at": e["recorded_at"], "origin": e["origin"]}
                for e in rows]
