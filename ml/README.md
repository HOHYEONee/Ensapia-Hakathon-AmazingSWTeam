# Q5 — Persona-conditioned student model (phase 1)

`FeatureExtractor.extract(TradeRequest, persona_id)` is the same deterministic
mapping as `extract(TradeScenario, persona_id, scenario=True)`. All quantities
are counterparty-oriented: receives = requester give; gives = requester receive.
Only persona_id is categorical; the rest are numeric or None. Quantity-weighted
counts, demand statistics and signed contrasts preserve rarity categories
without assigning arbitrary SR/R/N values. None is unknown, not zero. Means
over known items include a coverage feature; wish totals require full coverage.
No item IDs, labels, teacher reasons, tags, profile_origin or group IDs in X.
Structured personal rules are evaluated from inputs independently of teacher
labels. Confirmed required conflicts are available separately to the future
inference layer. Official feasibility belongs to the service gate, not the
student. History counts do not establish who made a decision.

`ml.data.load_rows(scenarios_path, labels_path)` validates both contracts and
joins the exact 8 personas per scenario. `allow_partial=True` explicitly permits
a pilot subset, still requiring all 8 per selected scenario. Output metadata
contains scenario_id and group_id separately; group-aware splits must use the
latter. Only valid-track scenarios are for training. Edge tracks are supported
by the feature extractor for inference, not training.

Phase 2: train Logistic Regression, Random Forest, CatBoost, evaluate on
held-out groups, use train-only preprocessing; persona ablation on identical
splits. Rare abstain support must be checked. Phase 3: contract-compatible
inference, factual explanations and actor-aware personalization. No model,
measured accuracy or user personalization is claimed in phase 1.

Test: `py -m unittest discover -s tests -v` after installing contracts requirements.
