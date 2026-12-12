"""Q3: helper character state and template dialogue. No LLM call, no API key.

The character reports what was checked and where the evidence comes from. It does not
recommend accepting or rejecting, does not congratulate, and never voices a score or a
success likelihood. `FORBIDDEN` is enforced by tests over every generated line.
"""
import json
from pathlib import Path

CONFIG = json.loads((Path(__file__).with_name("character.json")).read_text(encoding="utf-8"))

FORBIDDEN = ("추천", "축하", "확률", "점수", "성사", "수락하세요", "거절하세요", "받아들이세요",
             "이득", "손해", "불공정", "불리한", "유리한", "%")

# kit animation per state: `base` loops, `play` runs once (mascot.js setState / play)
STATES = {
    "greeting":  {"label": "첫 인사", "base": "idle", "play": "greet"},
    "guide":     {"label": "입력 안내", "base": "waiting", "play": None},
    "analyzing": {"label": "살펴보는 중", "base": "thinking", "play": None},
    "clear":     {"label": "걸리는 점이 적어요", "base": "idle", "play": "greet"},
    "caution":   {"label": "살펴볼 점이 있어요", "base": "waiting", "play": "surprise"},
    "need_info": {"label": "정보가 더 필요해요", "base": "thinking", "play": None},
    "blocked":   {"label": "교환 조건을 확인해요", "base": "error", "play": None},
    "error":     {"label": "문제가 생겼어요", "base": "error", "play": "surprise"},
    "result":    {"label": "결과를 적어 뒀어요", "base": "idle", "play": None},
}

QUICK_REPLIES = (("why", "왜 주의해야 해?"), ("perspectives", "다른 관점도 보고 싶어."),
                 ("remove", "이 아이템을 빼면 어때?"), ("swap", "다른 아이템으로 바꾸면?"),
                 ("checklist", "무엇을 확인해야 해?"))

STATIC_LINES = {
    "greeting": ["안녕하세요, 교환 제안을 같이 살펴보는 {name}예요.",
                 "주고받을 아이템을 골라 주시면 규칙과 근거를 하나씩 짚어 드릴게요. 결정은 언제나 직접 하시는 거예요."],
    "guide": ["먼저 ‘내가 줄 아이템’과 ‘내가 받을 아이템’을 골라 주세요.",
              "상대의 위시리스트나 마이룰은 아는 만큼만 적어 주세요. 모르는 건 모르는 대로 둘게요."],
    "analyzing": ["규칙을 확인하고 아이템을 나란히 놓아 보는 중이에요…"],
    "error": ["앗, 살펴보는 중에 문제가 생겼어요.", "입력을 바꾸지 않았다면 잠시 뒤에 다시 시도해 주세요."],
}

RESULT_LINES = {
    "pending": ["대기 중으로 적어 뒀어요.", "공식 안내로는 상대 응답이 24시간 동안 없으면 요청이 자동으로 취소돼요."],
    "accepted": ["상대가 받아들였다고 적어 뒀어요.", "교환이 끝나면 ‘교환 완료’로 바꿔 주세요."],
    "completed": ["교환이 끝났다고 적어 뒀어요.", "이번에 어떤 점을 중요하게 보셨는지 기억해 두면 다음 제안을 살필 때 도움이 돼요."],
    "rejected": ["거절로 적어 뒀어요.", "교환 기준은 사람마다 달라서 이런 일은 자연스러워요. 원하시면 구성을 바꿔서 다시 살펴볼게요."],
    "cancelled": ["취소로 적어 뒀어요.", "다른 제안을 살펴볼 때 다시 불러 주세요."],
    "expired": ["만료로 적어 뒀어요.", "공식 안내로는 요청에 쓴 GP와 아이템이 선물함으로 돌아와요. 게임에서 확인해 주세요."],
}
RESULT_ANIMATION = {"pending": ("waiting", None), "accepted": ("idle", "greet"), "completed": ("idle", "greet"),
                    "rejected": ("idle", None), "cancelled": ("idle", None), "expired": ("idle", None)}


def _fmt(lines):
    return [line.format(name=CONFIG["name"]) for line in lines]


def static_state(state):
    return {"state": state, **STATES[state], "lines": _fmt(STATIC_LINES[state])}


def decide_state(official_status, personal_status, cautions, rules_known, analysis, model_connected):
    if official_status == "blocked":
        return "blocked"
    if cautions:
        return "caution"
    if model_connected and (analysis["risk_level"] in ("medium", "high")
                            or analysis["assessment"] == "unfavorable"):
        return "caution"
    if not rules_known or personal_status == "unknown":
        return "need_info"
    if model_connected and analysis["assessment"] == "unknown":
        return "need_info"
    return "clear"


def _headline(state, cautions, to_check, blocked_titles):
    n_check = len(to_check)
    if state == "blocked":
        return [f"입력해 주신 정보로는 공식 교환 조건에 맞지 않는 항목이 있어요: {', '.join(blocked_titles[:2])}.",
                "이 부분은 취향 문제가 아니라 게임의 규칙이라서 먼저 확인이 필요해요."]
    if state == "caution" and not cautions:
        return ["모델의 참고 관점에서 살펴볼 점이 있어요.", "아래 근거와 실제 교환 조건을 확인해 주세요."]
    if state == "caution":
        first = cautions[0]["title"]
        more = f" 외 {len(cautions) - 1}가지" if len(cautions) > 1 else ""
        second = ("상대가 필수라고 적어 둔 조건이에요. 구성을 바꿔 보거나 상대에게 직접 물어볼 수 있어요."
                  if cautions[0]["kind"] == "myrule_required" else
                  "어떻게 볼지는 사람마다 달라요. 아래 근거를 보고 직접 판단해 주세요.")
        return [f"한번 살펴볼 점이 있어요: {first}{more}.", second]
    if state == "need_info":
        return ["아직 모르는 정보가 있어서 살펴볼 수 있는 범위가 좁아요.",
                f"확인하면 좋은 항목을 {n_check}개 정리해 뒀어요. 모르는 값은 추측하지 않았어요."]
    tail = (f"다만 게임에서 직접 확인할 항목이 {n_check}개 남아 있어요." if n_check
            else "입력하신 범위에서 확인할 수 있는 건 모두 봤어요.")
    return ["입력해 주신 범위에서는 따로 걸리는 점이 적었어요.", tail]


def _source_note(item, sources):
    labels = list(dict.fromkeys(sources[s]["kind_label"] for s in item["source_ids"] if s in sources))
    return f" (근거: {' · '.join(labels)})" if labels else ""


def build(state, *, cautions, more_cautions, to_check, perspectives, sources, mode, blocked_titles):
    lines = _headline(state, cautions, to_check, blocked_titles)

    if cautions:
        why = [f"{c['title']} — {c['message']}{_source_note(c, sources)}" for c in cautions]
        if more_cautions:
            why.append(f"이 밖에도 살펴볼 항목이 {more_cautions}개 더 있어요. 아래 목록에서 확인해 주세요.")
    else:
        why = ["지금 입력으로는 따로 ‘주의’로 표시한 항목이 없어요.",
               "그래도 확인하지 못한 정보가 남아 있을 수 있으니 ‘무엇을 확인해야 해?’도 눌러 봐 주세요."]

    view = [f"{v['message']}{_source_note(v, sources)}" for v in perspectives["viewpoints"][:3]]
    if perspectives["has_model_results"]:
        view.append("성향이 다른 가상 이용자 8종의 판단도 아래에 정리해 뒀어요. 실제 이용자의 응답이 아니라 합성 판단이에요.")
    else:
        view.append("지금은 ML 모델이 연결되지 않은 Mock 모드예요. 성향별 판단은 모델이 연결되면 보여 드리고, "
                    "지금은 각 성향이 평소 무엇을 눈여겨보는지만 볼 수 있어요.")

    if to_check:
        check = [f"{t['title']}: {t['message']}" for t in to_check[:4]]
        if len(to_check) > 4:
            check.append(f"이 밖에 {len(to_check) - 4}개가 더 있어요. 아래 ‘게임에서 확인할 항목’에 모두 적어 뒀어요.")
    else:
        check = ["입력하신 범위에서는 추가로 확인이 필요한 항목이 없어요.",
                 "게임 화면의 실제 표시와 다를 수 있으니 교환 전에 한 번 더 봐 주세요."]

    replies = {
        "why": {"lines": why, "focus": "cautions"},
        "perspectives": {"lines": view, "focus": "perspectives"},
        "checklist": {"lines": check, "focus": "to_check"},
        "remove": {"lines": ["빼 보고 싶은 아이템을 눌러 주세요. 그 아이템을 뺀 제안으로 다시 살펴보고, 달라진 점을 알려 드릴게요."],
                   "focus": "remove"},
        "swap": {"lines": ["바꾸고 싶은 아이템을 눌러 주세요. 새 아이템을 고르면 다시 살펴보고, 달라진 점을 알려 드릴게요."],
                 "focus": "swap"},
    }
    return {"state": state, **STATES[state], "name": CONFIG["name"], "lines": lines,
            "quick_replies": [{"id": key, "label": label} for key, label in QUICK_REPLIES],
            "replies": replies}


REACTION_LINES = {
    ("favorable", "completed"): "이번 기록은 앞서 살펴본 가상 이용자 관점과 같은 방향이네요.",
    ("favorable", "rejected"): "앗, 앞서 살펴본 가상 이용자 관점과 다른 결과네요. 실제 상대의 기준은 다를 수 있어요.",
    ("unfavorable", "completed"): "앗, 앞서 살펴본 가상 이용자 관점과 다른 결과네요. 실제 상대의 기준은 다를 수 있어요.",
    ("unfavorable", "rejected"): "이번 기록은 앞서 살펴본 가상 이용자 관점과 같은 방향이네요.",
}
CONFLICT_COMPLETED = "앞서 확인한 필수 조건과 다른 기록이에요. 게임의 실제 조건과 입력 정보를 다시 확인해 주세요."


def result_reaction(result, analysis=None):
    base, play = RESULT_ANIMATION[result]
    lines = list(RESULT_LINES[result])
    if analysis:
        if result == "completed" and analysis.get("rule_conflicts"):
            lines.append(CONFLICT_COMPLETED)
            play = "surprise"
        elif not analysis.get("rule_conflicts"):
            assessment = analysis.get("assessment")
            extra = REACTION_LINES.get((assessment, result))
            if extra:
                lines.append(extra)
                if (assessment, result) in (("favorable", "rejected"), ("unfavorable", "completed")):
                    play = "surprise"
    return {"state": "result", "label": STATES["result"]["label"], "base": base, "play": play,
            "name": CONFIG["name"], "lines": lines}


def all_template_lines():
    """Every static line, for the wording test."""
    lines = [line for group in (*STATIC_LINES.values(), *RESULT_LINES.values()) for line in group]
    return _fmt(lines + list(REACTION_LINES.values()) + [CONFLICT_COMPLETED])
