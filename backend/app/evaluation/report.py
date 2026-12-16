"""Print the saved answer-evaluation results: the summary, then every failed question.

Run from the backend folder after `python -m app.evaluation.answer_eval`:

    python -m app.evaluation.report
"""

import json
import sys
import textwrap

from app.evaluation.answer_eval import RESULTS_DIR


def _wrap(label: str, text: str) -> str:
    return textwrap.fill(f"{label}: {text}", width=70, subsequent_indent="    ")


def main() -> None:
    files = sorted(RESULTS_DIR.glob("answers_*.jsonl"))
    if not files:
        sys.exit("No results yet. Run: python -m app.evaluation.answer_eval")
    for path in files:
        print(f"=== {path.name}")
        summary = path.with_suffix(".summary.json")
        if summary.exists():
            for key, value in json.loads(summary.read_text()).items():
                print(f"{key}: {value}")
        latest: dict[str, dict] = {}  # a question run again has a newer line; the last one counts
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                latest[record["id"]] = record
        records = list(latest.values())
        failed = [r for r in records if not r["passed"]]
        print(f"\n{len(failed)} failed of {len(records)}\n")
        for r in failed:
            print(f"--- {r['id']} ({r['category']})")
            print(_wrap("Question", r["question"]))
            print(_wrap("Problem", "; ".join(r["problems"])))
            print(_wrap("Status", r["status"]))
            print(_wrap("Answer", (r["answer"] or "")[:400]))
            cited = ", ".join(f"{d} / {s}" for d, s, _ in r["citations"]) or "none"
            print(_wrap("Cited", cited))
            print(_wrap("Conflicts", "; ".join(r["conflicts"]) or "none"))
            print(_wrap("Steps", " > ".join(r["steps"])))
            print()


if __name__ == "__main__":
    main()
