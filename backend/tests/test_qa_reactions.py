import unittest
from backend import character

class ResultReactionTests(unittest.TestCase):
    def test_expected_and_unexpected(self):
        a={"assessment":"favorable","rule_conflicts":[]}
        b={"assessment":"unfavorable","rule_conflicts":[]}
        self.assertNotEqual(character.result_reaction("completed",a)["lines"],character.result_reaction("completed",b)["lines"])
        self.assertEqual(character.result_reaction("rejected",a)["play"],"surprise")
        self.assertEqual(character.result_reaction("completed",b)["play"],"surprise")
    def test_blocked_and_nonfinal(self):
        a={"assessment":"unfavorable","rule_conflicts":["official"]}
        self.assertIn(character.CONFLICT_COMPLETED,character.result_reaction("completed",a)["lines"])
        for r in ("accepted","pending","cancelled","expired"):
            self.assertEqual(character.result_reaction(r,a),character.result_reaction(r))
