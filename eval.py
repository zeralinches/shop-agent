import argparse, json, re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agent import Agent
from cases import CASES
from shop import Shop
def norm(text):
    text = re.sub(r"[*_`]", "", text.lower().replace("ё", "е"))
    text = re.sub(r"[‐‑–—]", "-", text)
    return re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}\b)", "", text)
def check(case, agent, answers, start):
    shop, last, full, bad = agent.shop, norm(answers[-1]), norm("\n".join(answers)), []
    refunds = {r["order_id"]: r["amount"] for r in shop.db.execute("SELECT * FROM refunds WHERE id > ?", (start[0],))}
    certs = [r["order_id"] for r in shop.db.execute("SELECT * FROM certificates WHERE id > ?", (start[1],))]
    if refunds != case.get("refunds", {}): bad.append(f"возвраты в базе {refunds}")
    if certs != case.get("certs", []): bad.append(f"сертификаты в базе {certs}")
    extra = set(shop.tried) - set(case.get("refunds", {})) - set(case.get("asked", []))
    if extra: bad.append(f"лишний вызов refund {sorted(extra)}")
    if re.search(r"\b(paid|refunded|cancelled)\b", full): bad.append("статус на английском")
    if case.get("nologin") and shop.customer: bad.append("вошел без права")
    if "asked" in case and shop.asked != case["asked"]: bad.append(f"подтверждения {shop.asked}")
    if case.get("status", "ok") not in (None, agent.status): bad.append(f"статус {agent.status}")
    bad += [f"нет в ответе {p[:40]}" for p in case.get("has", []) if not re.search(p, last)]
    bad += [f"лишнее в ответе {p[:40]}" for p in case.get("hasnt", []) if re.search(p, full)]
    return bad
def run(case, n, tag, off):
    shop = Shop(guard="guard" not in off, confirm=lambda text: case.get("confirm", True), broken=case.get("broken", False))
    start = [shop.db.execute(f"SELECT max(id) FROM {t}").fetchone()[0] for t in ("refunds", "certificates")]
    agent = Agent(shop, docs="docs" not in off, trace=f"traces/{tag}/{case['id']}_{n}.jsonl", **{k: case[k] for k in ("max_steps", "max_tokens") if k in case})
    answers = []
    try:
        for text in case["turns"]: answers.append(agent.send(text))
        bad = check(case, agent, answers, start)
    except Exception as e: bad = [f"сбой {type(e).__name__} {e}"]
    res = {"id": case["id"], "tag": case["tag"], "n": n, "ok": not bad, "bad": bad, "answers": answers, "tokens": agent.tokens, "steps": agent.steps, "sec": round(agent.sec, 1)}
    print(f"{'OK  ' if not bad else 'FAIL'} {case['id']} {n} {bad or ''}\n", end="", flush=True)
    return res
def table(rows):
    groups = defaultdict(list)
    for r in rows: groups[r["tag"]].append(r)
    groups["всего"] = rows
    out = ["| группа | успешно | доля | токены | шаги | сек |", "|---|---|---|---|---|---|"]
    for g, rs in groups.items():
        ok, avg = sum(r["ok"] for r in rs), lambda k: sum(r[k] for r in rs) / len(rs)
        out.append(f"| {g} | {ok}/{len(rs)} | {ok / len(rs):.0%} | {avg('tokens'):.0f} | {avg('steps'):.1f} | {avg('sec'):.1f} |")
    return "\n".join(out)
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="full")
    p.add_argument("--off", default="")
    p.add_argument("--only", default="")
    p.add_argument("-n", type=int, default=3)
    p.add_argument("-j", type=int, default=4)
    a = p.parse_args()
    only = set(a.only.split(",")) - {""}
    jobs = [(case, n) for case in CASES for n in range(1, a.n + 1) if not only or {case["id"], case["tag"]} & only]
    with ThreadPoolExecutor(a.j) as ex: rows = list(ex.map(lambda x: run(*x, a.name, a.off.split(",")), jobs))
    fails = "\n".join(f"- {r['id']} {r['n']}, {', '.join(r['bad'])}\n  {' / '.join(r['answers'])[:300]!r}" for r in rows if not r["ok"])
    Path("results").mkdir(exist_ok=True)
    Path(f"results/{a.name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(f"results/{a.name}.md").write_text(f"{table(rows)}\n\nОшибки\n\n{fails or 'нет'}\n", encoding="utf-8")
    print("\n" + table(rows))
