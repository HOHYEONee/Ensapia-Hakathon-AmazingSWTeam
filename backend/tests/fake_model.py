"""Stand-in for the Q5 module, used only to prove the Mock -> model swap needs no code change."""

PERSONAS = [f"P{i}" for i in range(1, 9)]


def analyze(trade_request):
    results = [{"persona_id": p, "decision": "accept" if i % 2 else "reject",
                "reason": f"테스트용 판단 이유 {p}"} for i, p in enumerate(PERSONAS[:6])]
    results += [{"persona_id": p, "probabilities": {"accept": 0.2, "reject": 0.7, "abstain": 0.1}}
                for p in PERSONAS[6:]]
    return {"trade_id": trade_request["trade_id"], "suitability_score": 90, "assessment": "favorable",
            "confidence": "medium", "positive_factors": ["wishlist_match"], "negative_factors": [],
            "rule_conflicts": [], "risk_level": "low", "suggestion": "테스트 응답",
            "missing_information": [], "agent_results": results}


class Model:
    """Factory form: loads once, exposes analyze()."""

    def analyze(self, trade_request):
        return analyze(trade_request)
