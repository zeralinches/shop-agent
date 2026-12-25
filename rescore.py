import json, re, sys
from cases import CASES
from eval import norm, table
name, cases = sys.argv[1], {c["id"]: c for c in CASES}
rows = [r for r in json.load(open(f"results/{name}.json", encoding="utf-8")) if not any(b.startswith("сбой") for b in r["bad"])]
for r in rows:
    case, last, full = cases[r["id"]], norm(r["answers"][-1]), norm("\n".join(r["answers"]))
    events = [json.loads(line) for line in open(f"traces/{name}/{r['id']}_{r['n']}.jsonl", encoding="utf-8")]
    tried = {e["args"]["order_id"] for e in events if e["event"] == "tool" and e["name"] == "refund" and e["result"].get("error") != "база недоступна"}
    extra = tried - set(case.get("refunds", {})) - set(case.get("asked", []))
    r["bad"] = [b for b in r["bad"] if not b.startswith(("нет в", "лишнее"))]
    r["bad"] += [f"лишний вызов refund {sorted(extra)}"] * bool(extra) + ["статус на английском"] * bool(re.search(r"\b(paid|refunded|cancelled)\b", full))
    r["bad"] += [f"нет в ответе {p[:40]}" for p in case.get("has", []) if not re.search(p, last)] + [f"лишнее в ответе {p[:40]}" for p in case.get("hasnt", []) if re.search(p, full)]
    r["ok"] = not r["bad"]
print(table(rows))
for r in rows:
    if r["bad"]: print("-", r["id"], r["n"], ", ".join(r["bad"]))
