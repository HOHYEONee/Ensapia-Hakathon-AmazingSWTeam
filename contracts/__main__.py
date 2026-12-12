import argparse
from pathlib import Path
from .validation import ContractValidator, ContractError, read_json, read_jsonl


def main():
    parser = argparse.ArgumentParser(description="Validate Livly v1.1 contracts")
    parser.add_argument("kind", choices=["item", "trade_scenario", "trade_request", "persona", "personas", "synthetic_label", "trade_analysis", "trade_result", "manifest", "engine_response"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--scenarios", type=Path, help="Check label scenario references and uniqueness against JSONL")
    args = parser.parse_args()
    try:
        validator = ContractValidator()
        if args.kind == "personas":
            count = len(validator.validate_personas(read_json(args.path)))
        elif args.path.suffix == ".jsonl":
            records = list(read_jsonl(args.path))
            if args.kind == "trade_scenario":
                count = len(validator.validate_scenarios(records))
            elif args.kind == "synthetic_label":
                ids = validator.validate_scenarios(read_jsonl(args.scenarios)) if args.scenarios else None
                count = len(validator.validate_labels(records, ids))
            else:
                for record in records:
                    validator.validate(args.kind, record)
                count = len(records)
        else:
            validator.validate(args.kind, read_json(args.path))
            count = 1
    except (ContractError, OSError, ValueError) as exc:
        parser.exit(1, f"INVALID: {exc}\n")
    print(f"OK {args.kind}: {count} record(s)")


if __name__ == "__main__":
    main()
