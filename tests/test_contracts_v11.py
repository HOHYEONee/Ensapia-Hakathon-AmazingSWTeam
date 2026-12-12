"""Run from the repository root: python -m unittest discover -s tests -v."""
import copy
from pathlib import Path
import unittest

from contracts import ContractError, ContractValidator, canonical_group_id, engine_payload, validate_result_link, read_jsonl
from contracts.validation import read_json

ROOT = Path(__file__).resolve().parent.parent


def mock(name):
    return read_json(ROOT / 'mocks' / (name + '.json'))


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validator = ContractValidator()

    def check(self, kind, value):
        return self.validator.validate(kind, value)

    def test_real_id_mock_scenario_and_request(self):
        self.check('trade_scenario', mock('trade_scenario'))
        self.check('trade_request', mock('trade_request'))
        for name in ('blocked', 'unknown'):
            self.check('trade_scenario', mock('scenario_' + name))

    def test_other_mocks(self):
        self.check('persona', mock('persona'))
        self.check('synthetic_label', mock('synthetic_label'))
        for name in ('favorable', 'unfavorable', 'unknown', 'blocked'):
            self.check('trade_analysis', mock('analysis_' + name))
        for name in ('pending', 'accepted', 'completed', 'rejected', 'cancelled', 'expired'):
            self.check('trade_result', mock('result_' + name))

    def test_payload_excludes_envelope_keys(self):
        request = mock('trade_request')
        payload = engine_payload(request)
        self.assertEqual(payload, request['engine_request'])
        self.assertNotIn('trade_id', payload)
        payload['proposal']['give'][0]['quantity'] = 2
        self.assertEqual(request['engine_request']['proposal']['give'][0]['quantity'], 1)

    def test_payload_rejects_unknown_key(self):
        request = mock('trade_request')
        request['engine_request']['trade_id'] = request['trade_id']
        with self.assertRaises(ContractError):
            self.check('trade_request', request)

    def test_group_direction_and_line_order(self):
        p = mock('trade_scenario')['engine_request']['proposal']
        self.assertEqual(canonical_group_id(p), canonical_group_id({'give':p['receive'], 'receive':p['give']}))
        self.assertEqual(canonical_group_id(p), mock('trade_scenario')['group_id'])

    def test_group_aggregates_duplicate_lines(self):
        p = mock('trade_scenario')['engine_request']['proposal']
        q = copy.deepcopy(p)
        p['give'].append(copy.deepcopy(p['give'][0]))
        q['give'][0]['quantity'] = 2
        self.assertEqual(canonical_group_id(p), canonical_group_id(q))

    def test_reject_wrong_group(self):
        s = mock('trade_scenario'); s['group_id'] = '0' * 64
        with self.assertRaises(ContractError): self.check('trade_scenario', s)

    def test_reject_unknown_catalog_id(self):
        r = mock('trade_request'); r['engine_request']['proposal']['give'][0]['item_id'] = 'fake/99999'
        with self.assertRaises(ContractError): self.check('trade_request', r)

    def test_reject_same_id_on_both_sides(self):
        r = mock('trade_request'); p = r['engine_request']['proposal']; p['receive'] = copy.deepcopy(p['give'])
        with self.assertRaises(ContractError): self.check('trade_request', r)

    def test_reject_nonpositive_or_boolean_quantity(self):
        for quantity in (0, -1, True, 1.0, 1.5):
            r = mock('trade_request'); r['engine_request']['proposal']['give'][0]['quantity'] = quantity
            with self.assertRaises(ContractError): self.check('trade_request', r)

    def test_missing_information_is_not_rewritten(self):
        r = mock('trade_request'); r['engine_request']['counterparty']['rules'] = None
        self.check('trade_request', r)
        self.assertIsNone(r['engine_request']['counterparty']['rules'])
        r['engine_request']['counterparty']['rules'] = []
        self.check('trade_request', r)
        self.assertEqual(r['engine_request']['counterparty']['rules'], [])

    def test_profile_origin(self):
        s = mock('trade_scenario'); s['engine_request']['profile_origin'] = 'user_reported'
        with self.assertRaises(ContractError): self.check('trade_scenario', s)

    def test_future_history(self):
        r = mock('trade_request'); p = r['engine_request']['proposal']
        h = {'offered_items': p['receive'], 'received_items':p['give'], 'result':'completed', 'traded_at':'2026-12-13','is_simulated':True}
        r['counterparty_history'] = [h]
        with self.assertRaises(ContractError): self.check('trade_request', r)
        h['traded_at'] = '2026-12-12'; self.check('trade_request', r)

    def test_duplicate_scenario(self):
        s = mock('trade_scenario')
        with self.assertRaises(ContractError): self.validator.validate_scenarios([s, s])

    def test_jsonl_labels_and_scenario_link(self):
        ids = self.validator.validate_scenarios(read_jsonl(ROOT / 'mocks/scenarios.jsonl'))
        keys = self.validator.validate_labels(read_jsonl(ROOT / 'mocks/synthetic_labels.jsonl'), ids)
        self.assertEqual(keys, {('S001', 'P2')})
        label = mock('synthetic_label')
        with self.assertRaises(ContractError): self.validator.validate_labels([label, label], ids)
        with self.assertRaises(ContractError): self.validator.validate_labels([label], set())

    def test_persona_complete_set(self):
        personas = [dict(mock('persona'), persona_id=f'P{i}') for i in range(1,9)]
        self.assertEqual(len(self.validator.validate_personas(personas)), 8)
        with self.assertRaises(ContractError): self.validator.validate_personas(personas[:-1])

    def test_score_boundaries_and_unknown(self):
        for score, assessment in [(0,'unfavorable'),(35,'unfavorable'),(36,'neutral'),(64,'neutral'),(65,'favorable'),(100,'favorable'),(None,'unknown')]:
            a = mock('analysis_favorable'); a.update(suitability_score=score, assessment=assessment)
            self.check('trade_analysis', a)
        a = mock('analysis_favorable'); a['assessment']='neutral'
        with self.assertRaises(ContractError): self.check('trade_analysis', a)
        a = mock('analysis_unknown'); a['confidence']='high'
        with self.assertRaises(ContractError): self.check('trade_analysis', a)

    def test_required_conflict(self):
        a = mock('analysis_favorable'); a['rule_conflicts']=['필수 조건 위반']
        with self.assertRaises(ContractError): self.check('trade_analysis', a)

    def test_agent_distribution(self):
        a = mock('analysis_favorable'); a['agent_results']=[{'persona_id':'P1','probabilities':{'accept':0.5,'reject':0.3,'abstain':0.2}}]
        self.check('trade_analysis',a)
        a['agent_results'][0]['probabilities']['reject']=0.9
        with self.assertRaises(ContractError): self.check('trade_analysis', a)

    def test_result_correlation(self):
        a, r = mock('analysis_favorable'), mock('result_completed')
        validate_result_link(a,r)
        r['previous_suitability_score'] = 74
        with self.assertRaises(ContractError): validate_result_link(a,r)

    def test_manifest(self):
        m = dict(contract_version='1.1', dataset_sha256='a'*64, catalog_sha256='b'*64,
                 rules_version='1.0.0', corpus_sha256='c'*64, prompt_version=None, persona_version=None,
                 feature_version=None, model_version=None, seed=42, evaluated_at='2026-12-12T19:00:00+09:00')
        self.check('manifest',m)
        m['dataset_sha256']='bad'
        with self.assertRaises(ContractError): self.check('manifest',m)

    def test_real_catalog_and_standalone_payload(self):
        self.assertEqual(len(self.validator.items), 100)
        self.assertIsNone(self.validator.items["island_tree/00229"]["tradeable"])
        self.check("request_payload", engine_payload(mock("trade_scenario")))
        self.assertFalse((ROOT / "engine").exists())

    def test_rule_semantics_without_engine(self):
        invalid_rules = [
            [{"id":"r", "kind":"max_wish_gap", "strength":"required", "value":-1}],
            [{"id":"r", "kind":"max_wish_gap", "strength":"required", "value":1.0}],
            [{"id":"r", "kind":"received_sale_status", "strength":"required", "value":"bad"}],
            [{"id":"r", "kind":"received_acquisition_route", "strength":"required", "value":"bad"}],
            [{"id":"r", "kind":"forbid_received_item", "strength":"required", "value":None}],
            [{"id":"r", "kind":"same_rarity", "strength":"required", "value":1}],
            [{"id":"r", "kind":"same_rarity", "strength":"required"}] * 2,
        ]
        for rules in invalid_rules:
            with self.subTest(rules=rules):
                r = mock("trade_request")
                r["engine_request"]["counterparty"]["rules"] = rules
                with self.assertRaises(ContractError):
                    self.check("trade_request", r)
        r = mock("trade_request")
        r["engine_request"]["counterparty"]["rules"] = [
            {"id":"r", "kind":"received_sale_status", "strength":"required", "value":"ended"}]
        self.check("trade_request", r)

    def test_integer_and_request_time_semantics(self):
        r = mock("trade_request")
        r["engine_request"]["user"]["gp_balance"] = 150.0
        with self.assertRaises(ContractError):
            self.check("trade_request", r)
        r = mock("trade_request")
        r["engine_request"]["requested_at"] = "2026-12-13T00:00:00+09:00"
        with self.assertRaises(ContractError):
            self.check("trade_request", r)
        r = mock("trade_request")
        r["engine_request"]["evaluated_at"] = "2026-12-12T10:00:00"
        with self.assertRaises(ContractError):
            self.check("trade_request", r)

    def test_manifest_without_legacy_catalog(self):
        m = dict(contract_version="1.1", dataset_sha256="a"*64, catalog_sha256=None,
                 rules_version=None, corpus_sha256="c"*64, prompt_version=None,
                 persona_version=None, feature_version=None, model_version=None,
                 seed=None, evaluated_at="2026-12-12T19:00:00+09:00")
        self.check("manifest", m)

if __name__ == '__main__': unittest.main()
