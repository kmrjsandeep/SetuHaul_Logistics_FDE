"""Score message reading on the labelled set: python scripts/run_evals.py [--json]. Uses SETUHAUL_LLM if configured."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from setuhaul import evals  # noqa: E402
from setuhaul.llm import get_backend  # noqa: E402

report = evals.run(get_backend())
if "--json" in sys.argv:
    print(json.dumps(report, indent=2))
else:
    print(f"{report['fully_correct']}/{report['cases']} fully correct ({report['accuracy']:.0%}); false certainty: {report['false_certainty']}")
    for name, f in report["per_field"].items():
        print(f"  {name}: {f['correct']}/{f['of']}")
    for f in report["failures"]:
        print("  miss", f["id"], {k: (v["want"], v["got"]) for k, v in f["fields"].items() if not v["ok"]})
