"""Small, offline evidence index with explicit provenance and viewpoint groups."""

import re
import unicodedata

from .catalog import DATA, fingerprint, read_json

OFFICIAL = ("official.eligibility", "official.limit", "official.expiry")
TYPES = {"official", "community_practice", "personal_opinion"}


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


class KnowledgeIndex:
    def __init__(self, path=DATA / "knowledge.json"):
        data = read_json(path)
        self.entries = {row["id"]: row for row in data["sources"]}
        self.groups = data["disagreements"]
        if len(self.entries) != len(data["sources"]) or not set(OFFICIAL) <= self.entries.keys():
            raise ValueError("knowledge corpus is missing official entries or has duplicate IDs")
        for entry in self.entries.values():
            if entry["kind"] not in TYPES or not entry["url"].startswith("https://"):
                raise ValueError(f"invalid source: {entry['id']}")
        for group in self.groups:
            if not set(group["source_ids"]) <= self.entries.keys():
                raise ValueError(f"unknown disagreement source: {group['topic']}")
        self.digest = fingerprint(data)
        self.index = {key: normalize(" ".join((row["title"], row["summary"], *row["tags"])))
                      for key, row in self.entries.items()}

    def search(self, topics, query=None):
        tokens = set(re.findall(r"[^\W_]+", normalize(query or "")))
        scores = {}
        for key, row in self.entries.items():
            if key in OFFICIAL:
                continue
            tags = {normalize(tag) for tag in row["tags"]}
            score = 4 * len(topics & tags) + 3 * len(tokens & tags)
            score += sum(len(token) >= 2 and token in self.index[key] for token in tokens - tags)
            if score:
                scores[key] = score
        ranked = sorted(scores, key=lambda key: (-scores[key], key))[:6]
        ids = list(OFFICIAL) + ranked
        disagreements = []
        for group in self.groups:
            matching = sum(key in ranked for key in group["source_ids"])
            if group["topic"] in topics or matching >= 2:
                disagreements.append(group)
                ids.extend(group["source_ids"])
        return list(dict.fromkeys(ids)), disagreements

    def source(self, key):
        row = self.entries[key]
        return {
            "id": key, "kind": row["kind"], "title": row["title"], "url": row["url"],
            "verified_on": row["verified_on"], "summary": row["summary"],
            "locator": row["section"], "access": row["access"],
        }
