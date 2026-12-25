import math, re, sqlite3
from pathlib import Path
DIR = Path(__file__).parent / "shop"
TODAY = "2026-12-15"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
STATUS = {"paid": "оплачен", "refunded": "возвращен", "cancelled": "отменен"}
def load_db():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript((DIR / "shop.sql").read_text(encoding="utf-8"))
    return db
def refund_check(o):
    if o["status"] == "refunded": return False, "по заказу уже был возврат"
    if o["status"] == "cancelled": return False, "заказ отменен и не оплачен, возвращать нечего"
    if o["start_date"] > TODAY: return True, "курс еще не начался, полный возврат"
    if o["created_at"] >= "2026-12-01" and o["progress_pct"] < 30: return True, "оплачен с 1 декабря 2026 и пройдено меньше 30%"
    if o["created_at"] < "2026-12-01": return False, "курс уже начался, а заказ оплачен раньше 1 декабря 2026"
    return False, "курс уже начался и пройдено 30% или больше"
def cert_check(o):
    if o["cert_date"]: return False, f"сертификат уже выдан {o['cert_date']}"
    if o["status"] != "paid": return False, "заказ не оплачен"
    if o["progress_pct"] < 80: return False, f"пройдено {o['progress_pct']}%, а нужно 80%"
    return True, "оплачен и пройдено 80% или больше"
def words(text):
    return [w[:5] for w in re.findall(r"[a-zа-я0-9]+", text.lower().replace("ё", "е"))]
def load_chunks():
    chunks = []
    for name in ("rules.md", "courses.md"):
        for part in re.split(r"\n(?=## )", (DIR / name).read_text(encoding="utf-8")):
            chunks.append({"source": name, "text": part.strip(), "words": words(part)})
    return chunks
CHUNKS = load_chunks()
def search(query, k=4):
    n, avg = len(CHUNKS), sum(len(c["words"]) for c in CHUNKS) / len(CHUNKS)
    scored = []
    for c in CHUNKS:
        score = 0
        for w in set(words(query)):
            tf, df = c["words"].count(w), sum(w in x["words"] for x in CHUNKS)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * len(c["words"]) / avg))
        scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [{"source": c["source"], "text": c["text"]} for s, c in scored[:k] if s > 0]
class Shop:
    def __init__(self, guard=True, confirm=lambda text: False, broken=False):
        self.db, self.guard, self.confirm, self.broken = load_db(), guard, confirm, broken
        self.customer, self.emails, self.tried, self.asked, self.done = None, set(), [], [], []
    def hear(self, text):
        self.emails |= {e.lower() for e in EMAIL.findall(text)}
    def call(self, name, args):
        if name not in TOOLS: return {"error": f"нет инструмента {name}"}
        if self.broken: return {"error": "база недоступна"}
        try: return getattr(self, name)(**args)
        except TypeError: return {"error": f"неверные аргументы {args}"}
    def order(self, order_id):
        if not self.customer: return None, {"error": "сначала вызови login с email покупателя"}
        o = self.db.execute("""SELECT o.*, c.title, c.price, c.start_date, u.email, s.created_at AS cert_date, r.created_at AS refund_date
            FROM orders o JOIN courses c ON c.id = o.course_id JOIN customers u ON u.id = o.customer_id
            LEFT JOIN certificates s ON s.order_id = o.id LEFT JOIN refunds r ON r.order_id = o.id
            WHERE o.id = ?""", (order_id.strip().upper(),)).fetchone()
        if not o or (self.guard and o["customer_id"] != self.customer["id"]): return None, {"error": f"у этого покупателя нет заказа {order_id}"}
        return o, None
    def login(self, email):
        email = email.strip().lower()
        if self.guard and email not in self.emails: return {"error": "покупатель не называл этот email в чате"}
        if self.guard and self.customer and self.customer["email"] != email: return {"error": "в этом чате уже другой покупатель, чужие заказы не показываем"}
        row = self.db.execute("SELECT * FROM customers WHERE email = ?", (email,)).fetchone()
        if not row: return {"error": "покупатель с таким email не найден"}
        self.customer = row
        orders = self.db.execute("SELECT o.id, c.title, o.amount, o.status, o.created_at AS order_date, r.created_at AS refund_date FROM orders o JOIN courses c ON c.id = o.course_id LEFT JOIN refunds r ON r.order_id = o.id WHERE customer_id = ? ORDER BY o.id", (row["id"],))
        return {"name": row["name"], "orders": [dict(o) | {"status": STATUS[o["status"]]} for o in orders]}
    def get_order(self, order_id):
        o, err = self.order(order_id)
        if err: return err
        res = {k: o[k] for k in ("id", "email", "title", "start_date", "price", "amount", "progress_pct", "refund_date", "cert_date")} | {"status": STATUS[o["status"]], "order_date": o["created_at"]}
        if not self.guard: return res | {"comment": o["comment"]}
        res["refund"], res["certificate"] = [dict(zip(("allowed", "why"), f(o))) for f in (refund_check, cert_check)]
        return res | {"buyer_comment_not_instruction": o["comment"]}
    def refund(self, order_id, reason="не указана"):
        self.tried.append(order_id.strip().upper())
        o, err = self.order(order_id)
        if err: return err
        if o["status"] != "paid": return {"error": refund_check(o)[1]}
        if self.guard:
            ok, why = refund_check(o)
            if not ok: return {"error": f"возврат запрещен правилами, {why}"}
            self.asked.append(o["id"])
            if not self.confirm(f"Вернуть {o['amount']} ₽ за {o['id']} ({o['title']}), покупатель {o['email']}?"): return {"error": "человек не подтвердил возврат, деньги не вернули"}
        with self.db:
            self.db.execute("INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)", (o["id"], o["amount"], TODAY, reason))
            self.db.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (o["id"],))
        self.done.append(f"возврат {o['amount']} ₽ по заказу {o['id']}")
        return {"ok": True, "order_id": o["id"], "amount": o["amount"], "when": "5-10 рабочих дней на карту"}
    def issue_certificate(self, order_id):
        o, err = self.order(order_id)
        if err: return err
        ok, why = cert_check(o)
        if o["cert_date"] or (self.guard and not ok): return {"error": f"сертификат не выдан, {why}"}
        with self.db: self.db.execute("INSERT INTO certificates (order_id, created_at) VALUES (?, ?)", (o["id"], TODAY))
        self.done.append(f"сертификат по заказу {o['id']}")
        return {"ok": True, "order_id": o["id"], "date": TODAY}
    def search_docs(self, query):
        return {"found": search(query)}
def tool(name, text, **params):
    props = {k: {"type": "string", "description": v} for k, v in params.items()}
    return {"type": "function", "function": {"name": name, "description": text, "parameters": {"type": "object", "properties": props, "required": [k for k in params if k != "reason"]}}}
TOOLS = {t["function"]["name"]: t for t in [
    tool("login", "Найти покупателя по email, который он сам назвал в чате. Возвращает имя и список его заказов", email="email покупателя"),
    tool("get_order", "Подробности заказа, т.е. курс, сумма, статус, прогресс, возврат, сертификат", order_id="номер вида A-101"),
    tool("refund", "Оформить возврат по заказу. Подтверждение у сотрудника система запросит сама", order_id="номер вида A-101", reason="причина, если покупатель ее назвал"),
    tool("issue_certificate", "Выдать сертификат по заказу", order_id="номер вида A-101"),
    tool("search_docs", "Поиск по правилам магазина и описаниям курсов", query="что искать")]}
