"""Evidence registry. Every fact shown to the user links to one of these source kinds.

official  : published game help (contracts/eligibility.md)
community : community practice (agents/domain_knowledge.json)
opinion   : personal opinion collected from the community (same file)
dataset   : observed item data (dataset/items.json)
input     : what the user typed in
policy    : this project's own interpretation, kept separate from official rules
"""
import json

from .catalog import ROOT

HELP_URL = ("https://livly.zendesk.com/hc/ko/articles/5080628022681-"
            "%EA%B5%90%ED%99%98-%EA%B8%B0%EB%8A%A5%EC%97%90-%EB%8C%80%ED%95%B4-"
            "%EC%95%8C%EB%A0%A4%EC%A3%BC%EC%84%B8%EC%9A%94")

KIND_LABEL = {"official": "공식 규칙", "community": "커뮤니티 관행", "opinion": "개인 의견",
              "dataset": "관측 데이터", "input": "입력한 정보", "policy": "프로젝트 해석",
              "model": "모델 판단"}

# Transcribed from contracts/eligibility.md (owner: Q1). Not edited here, except that the screen
# writes the avatar term the Korean game uses (홈); the contract note keeps its own wording.
STATIC = {
    "official.eligibility": {
        "kind": "official", "title": "리블리 공식 도움말 · 교환 조건", "url": HELP_URL,
        "verified_on": "2026-12-11",
        "summary": "인계 ID 등록, 홈 레벨 10 이상, 친구 관계, 중복 아이템, 아이템 한 개당 30 GP가 필요하다."},
    "official.limit": {
        "kind": "official", "title": "리블리 공식 도움말 · 최대 수량", "url": HELP_URL,
        "verified_on": "2026-12-11",
        "summary": "한 번에 최대 8개의 아이템을 교환할 수 있다고 안내한다. 양측 합계인지 각자의 발송 기준인지는 "
                   "해당 문구에서 구체적으로 설명하지 않는다."},
    "official.expiry": {
        "kind": "official", "title": "리블리 공식 도움말 · 교환 취소", "url": HELP_URL,
        "verified_on": "2026-12-11",
        "summary": "상대방의 응답이 24시간 동안 없으면 요청이 자동으로 취소된다. 사용한 GP와 아이템은 선물함으로 돌아온다."},
    "policy.inventory": {
        "kind": "policy", "title": "프로젝트 해석 · 중복 보유", "url": None, "verified_on": None,
        "summary": "공식 안내의 ‘중복 아이템’ 조건을 ‘보내는 수량 + 1개 이상 보유’로 해석했습니다. "
                   "공식 문구의 정확한 판정 방식은 게임에서 확인해 주세요."},
    "policy.quantity": {
        "kind": "policy", "title": "프로젝트 해석 · 최대 8개", "url": None, "verified_on": None,
        "summary": "한쪽이 8개를 넘으면 위반, 양쪽 합계만 8개를 넘으면 ‘미확인’으로 둡니다. "
                   "공식 집계 방식이 확정되지 않았기 때문입니다."},
    "policy.comparison": {
        "kind": "policy", "title": "프로젝트 해석 · 위시 차이 표시 기준", "url": None, "verified_on": None,
        "summary": "같은 희귀도·같은 카테고리·같은 획득 경로·같은 판매 상태의 1:1 교환에서 내 아이템의 위시 수가 "
                   "2배 이상일 때만 ‘차이가 크다’고 표시합니다. 위시 수는 가격이 아닙니다."},
    "policy.trade_mode": {
        "kind": "policy", "title": "프로젝트 범위 · 교환 방식", "url": None, "verified_on": None,
        "summary": "공통 계약 v1.1은 아이템이 정해진 제안만 표현합니다. 교환 방식별 규칙은 적용하지 않았습니다."},
    "input.proposal": {"kind": "input", "title": "입력한 교환 제안", "url": None, "verified_on": None,
                       "summary": "이 화면에서 선택한 주는 아이템과 받는 아이템입니다."},
    "input.user": {"kind": "input", "title": "입력한 내 정보", "url": None, "verified_on": None,
                   "summary": "이 화면에서 입력한 내 레벨·GP·보유 수량 등입니다. 게임 데이터와 연동되지 않습니다."},
    "input.counterparty": {"kind": "input", "title": "입력한 상대 정보", "url": None, "verified_on": None,
                           "summary": "이 화면에서 입력한 상대의 위시리스트·마이룰 등입니다. 입력하지 않은 값은 추측하지 않습니다."},
}

_KNOWLEDGE_KIND = {"community_practice": "community", "personal_opinion": "opinion"}


def load_knowledge(path=None):
    return json.loads((path or ROOT / "agents/domain_knowledge.json").read_text(encoding="utf-8"))


def shown(text):
    """The knowledge file is a pinned model input and keeps its wording; the screen uses the
    Korean game term for the avatar (홈)."""
    return text.replace("호무", "홈")


def knowledge_sources(knowledge):
    return {row["id"]: {"kind": _KNOWLEDGE_KIND.get(row["kind"], "opinion"), "title": shown(row["title"]),
                        "url": row["url"], "verified_on": row["verified_on"], "summary": shown(row["summary"])}
            for row in knowledge["sources"]}


def with_labels(sources):
    return {key: {**value, "kind_label": KIND_LABEL[value["kind"]]} for key, value in sources.items()}
