"""Compare rule and assisted status on the same conversations and answers."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fuqianhecha.analyzer import BaselineAnalyzer
from fuqianhecha.assist import AssistUnavailable, ModelConfig, run_assist


def evaluate(cases, model):
    analyzer = BaselineAnalyzer()
    predictions = []
    for case in cases:
        scenario = case["scenario"]
        text = case["text"]
        original = analyzer.analyze(text, scenario=scenario)
        for phase, answer in (("initial", ""), ("after_answer", case["answer"])):
            baseline = (
                analyzer.analyze(f"{text}。\n用户补充：{answer}", scenario=scenario)
                if answer else original
            )
            entry = {
                "id": case["id"], "phase": phase,
                "expected": case[f"expected_{phase}"], "rules": baseline.status.value,
            }
            if model is not None:
                begin = perf_counter()
                try:
                    assisted = run_assist(analyzer, text, scenario, "HK", answer, model=model)
                except AssistUnavailable as error:
                    entry["ai_error"] = str(error)
                else:
                    entry["ai"] = assisted["report"]["status"]
                    entry["added_evidence"] = assisted["observations"]
                    entry["questions"] = assisted["questions"]
                    entry["rejected_signals"] = assisted["rejected_signals"]
                    if assisted["baseline_status"] != entry["rules"]:
                        raise RuntimeError("Rule and AI comparison inputs do not match")
                entry["seconds"] = round(perf_counter() - begin, 2)
            predictions.append(entry)
    return predictions


def metrics(rows, key):
    risk_rows = [row for row in rows if row["expected"] == "risk_signals"]
    clear_rows = [row for row in rows if row["expected"] == "no_obvious_signals"]
    return {
        "matched": sum(row.get(key) == row["expected"] for row in rows),
        "total": len(rows),
        "risk_found": sum(row.get(key) == "risk_signals" for row in risk_rows),
        "risk_total": len(risk_rows),
        "clear_flagged": sum(row.get(key) == "risk_signals" for row in clear_rows),
        "clear_total": len(clear_rows),
        "errors": sum(key not in row for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-only", action="store_true")
    parser.add_argument("--limit", type=int, help="Limit cases for a rehearsal")
    options = parser.parse_args()
    cases = json.loads((ROOT / "data/assist_eval_cases.json").read_text())
    if options.limit is not None:
        if options.limit < 1:
            parser.error("--limit must be positive")
        cases = cases[:options.limit]
    model = None if options.rules_only else ModelConfig.from_env()
    if model is None and not options.rules_only:
        parser.error("Configure FQH_AI_MODEL or use --rules-only")
    predictions = evaluate(cases, model)
    summary = {}
    for phase in ("initial", "after_answer"):
        rows = [row for row in predictions if row["phase"] == phase]
        summary[phase] = {"rules": metrics(rows, "rules")}
        if model is not None:
            summary[phase]["ai"] = metrics(rows, "ai")
    print(json.dumps({
        "case_count": len(cases), "synthetic": True,
        "model": model.name if model else None, "summary": summary, "predictions": predictions,
    }, ensure_ascii=False, indent=2))
    return int(any(row.get("ai_error") for row in predictions))


if __name__ == "__main__":
    raise SystemExit(main())
