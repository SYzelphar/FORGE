"""Where do the ranks go? Source-role breakdown of saved retrieval results (no models, no index needed).

    backend\\.venv\\Scripts\\python.exe scripts\\analyze_retrieval_results.py                       # baseline run
    backend\\.venv\\Scripts\\python.exe scripts\\analyze_retrieval_results.py --tag query_aware --weak 0.5
    backend\\.venv\\Scripts\\python.exe scripts\\analyze_retrieval_results.py --tag httpx_baseline --dataset httpx_0_29_0

Reads docs/eval/retrieval_results_<tag>.json (written by evaluate_retrieval.py) and reports, per mode:
* which kind of chunk is ranked first, and the share of the top-5 taken by implementation code, tests and docs;
* how many labelled answers are tests or docs (the labels mark implementation code only);
* with --weak, every question whose MRR@10 is below the threshold, with what outranked the answer.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from _bootstrap import BACKEND_DIR, PROJECT_ROOT

from app.retrieval.source_roles import source_role as role  # the same definition the code_first rule uses

DATASETS = BACKEND_DIR / "app" / "evaluation" / "datasets"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tag", default="baseline")
    parser.add_argument("--dataset", default="requests_v2_32_3", help="dataset file in app/evaluation/datasets, without .json")
    parser.add_argument("--mode", default="auto", help="mode for the --weak listing")
    parser.add_argument("--weak", type=float, default=None, help="list questions with MRR@10 below this")
    args = parser.parse_args()
    results = json.loads((PROJECT_ROOT / "docs" / "eval" / f"retrieval_results_{args.tag}.json").read_text(encoding="utf-8"))
    dataset = json.loads((DATASETS / f"{args.dataset}.json").read_text(encoding="utf-8"))
    if dataset["name"] != results["dataset"]:
        raise SystemExit(f"Run '{args.tag}' is for {results['dataset']}, not {dataset['name']}: pass the matching --dataset.")

    print(f"Run '{args.tag}' ({results['generated_at']}), {len(dataset['questions'])} questions\n")
    print(f"{'mode':14} {'rank 1: code/test/doc':>22}   top-5 share: code  test  doc")
    for mode in results["modes"]:
        first = Counter(role(q["top5"][0].split(":")[0]) for q in mode["per_question"] if q["top5"])
        top5 = Counter(role(hit.split(":")[0]) for q in mode["per_question"] for hit in q["top5"])
        n = sum(top5.values())
        print(f"{mode['mode']:14} {first['code']:>10}/{first['test']}/{first['doc']:<9}"
              f"{top5['code'] / n:>16.0%} {top5['test'] / n:>5.0%} {top5['doc'] / n:>4.0%}")

    labels = Counter(role(e["path"]) for q in dataset["questions"] for e in q["expected"])
    print(f"\nLabelled answers by role: {dict(labels)} (tests and docs are never labelled relevant)")

    if args.weak is not None:
        gold = {q["id"]: q["expected"] for q in dataset["questions"]}
        mode = next(m for m in results["modes"] if m["mode"] == args.mode)
        weak = [q for q in mode["per_question"] if q["metrics"]["mrr@10"] < args.weak]
        print(f"\n{args.mode}: {len(weak)} questions with MRR@10 < {args.weak}")
        for q in weak:
            print(f"\n{q['id']} [{q['category']}] MRR@10 {q['metrics']['mrr@10']:.2f}: {q['query']}")
            print("  expected: " + "; ".join(f"{e['path']} {e.get('symbol', '')}".strip() for e in gold[q["id"]]))
            for hit in q["top5"]:
                print(f"  {role(hit.split(':')[0]):4}  {hit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
