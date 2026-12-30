"""Deterministic work orders and an independent Python oracle. No browser calls."""
from inputs import encode

APPS = ("inbox", "cart", "stock", "notes", "calendar")
DRIVERS = ("flesh", "playwright", "cdp")
FAULTS = ("wrong", "duplicate", "postsave", "conflict")
FRAMEWORK = {"inbox": "react.js", "cart": "vue.js", "notes": "codemirror.js"}
CAPS = ("module", "import", "storage", "db", "worker", "canvas", "frame", "shadow", "resize", "form")
GESTURES = ("shadow", "frame", "file", "picker", "tab")
FIELDS = ["#ready", "#job", "#problem"]
FINAL = ["#summary", "#saved", "#receipt", "#problem"]
VIEWPORT = (1100, 760)


def fixture(app, seed):
    """Return the public bootstrap, assignment, first ready text, visible summary and expected write."""
    if app == "inbox":
        teams = ("Orders", "Delivery", "Accounts", "Returns")
        items = [dict(id=f"TK{1100+i}", title=("Parcel delayed", "New address", "Wrong label")[i % 3],
                      team=teams[i % 4], revision=(seed + i) % 7 + 1) for i in range(120)]
        target = items[(29 * seed + 11) % len(items)]
        key, note = target["id"], f"Reviewed café order {seed}"
        return (dict(items=items), key, "120 open tickets", f"{key} / Resolved / {note}",
                dict(id=key, note=note, state="Resolved", revision=target["revision"]))
    if app == "cart":
        items = [dict(id=f"P{101+i}", title=f"Field kit {i+1}", cents=2400 + 73 * i + seed % 30)
                 for i in range(9)]
        target = items[(seed * 5 + 2) % 9]
        cents = 2 * target["cents"] - 525
        return (dict(items=items), target["id"], "9 products", f"2 items / {cents // 100}.{cents % 100:02}",
                dict(id=target["id"], quantity=2, cents=cents, code="SPRING"))
    if app == "stock":
        items = [dict(id=f"S{1201+i}", bin=f"R{1+i%21}-{1+i//21}", units=(i*47 + seed) % 241)
                 for i in range(240)]
        target = next(row for row in items if row["units"] in (7 + seed % 24, 8 + seed % 24))
        new = target["units"] + 13
        return (dict(items=items), target["id"], "240 warehouse records", f"{target['id']} / {new} in stock",
                dict(id=target["id"], bin=target["bin"], previous=target["units"], units=new))
    if app == "notes":
        key = f"Memo {110 + seed}"
        decision = f"Approved release {seed}"
        draft = f"{key}\n\nReview deliveries\nReconcile counts\nAwait decision"
        return (dict(id=key, draft=draft, decision=decision, revision=seed + 1), key, f"Edit {key}",
                "6 lines / " + decision, dict(id=key, content=draft + "\n" + decision, revision=seed + 1))
    if app == "calendar":
        items = [dict(id=f"D{i}", day=f"2027-01-{10+i//3}", time=f"{10+2*(i%3)}:30") for i in range(12)]
        slot, name = items[(seed * 7 + 1) % 12], f"Alex {seed}"
        return (dict(items=items), slot["id"], "Choose a time", f"{slot['day']} at {slot['time']} / {name}",
                dict(id=slot["id"], attendee=name, start=slot["day"] + "T" + slot["time"]))
    if app == "address":
        key, town = f"A{seed}", f"North Bay {seed}"
        return (dict(id=key), key, "Edit address", f"{key} / {town}", dict(id=key, town=town))
    raise ValueError(app)


def click(selector):
    return dict(op="click", selector="#" + selector)


def fill(selector, value):
    return dict(op="fill", selector="#" + selector, value=str(value))


def check(selector, value, op="expectText"):
    return dict(op=op, selector="#" + selector, value=str(value))


def goto(url):
    return dict(op="goto", url=url)


def plan(app, seed, url, fault=""):
    data, task, ready, summary, record = fixture(app, seed)
    open_page = [goto(url), check("ready", ready)]
    if app == "inbox":
        team = next(x["team"] for x in data["items"] if x["id"] == task)
        steps = [fill("q", task), check("matches", "1 results"), click("open-" + task),
                 check("chosen", task + " / " + team), fill("note", record["note"]), click("close"),
                 check("summary", summary), click("save")]
    elif app == "cart":
        title = next(x["title"] for x in data["items"] if x["id"] == task)
        steps = [click("buy-" + task), check("chosen", title), click("more"), check("quantity", "Quantity 2"),
                 fill("code", "WINTER"), click("apply"), check("discount", "Coupon expired"),
                 fill("code", "SPRING"), click("apply"), check("discount", "Coupon applied"),
                 check("summary", summary), click("order")]
    elif app == "stock":
        steps = [click("sort"), check("order", "High to low"), click("edit-" + task),
                 check("chosen", task + " / " + record["bin"]),
                 check("count", record["previous"], "expectValue"), fill("count", record["units"]),
                 check("summary", summary), click("save")]
    elif app == "notes":
        steps = [click("insert"), check("summary", summary), click("undo"), check("summary", "5 lines / Await decision"),
                 click("redo"), check("summary", summary), click("publish")]
    elif app == "calendar":
        steps = [click("pick-" + task), check("chosen", record["start"].replace("T", " at ")),
                 fill("name", record["attendee"]), click("draft"), check("summary", "Draft stored"),
                 goto(url), check("ready", "Restored draft"), check("name", record["attendee"], "expectValue"),
                 check("summary", summary), click("book")]
    else:
        steps = [fill("town", record["town"]), check("summary", summary), click("save")]
    steps.append(check("receipt", "Recorded " + str(seed)))
    return open_page, steps, [ready, task, ""], [summary, encode(record).decode(), "Recorded " + str(seed), ""]


def expected_log(app, seed, fault=""):
    _, _, _, _, record = fixture(app, seed)
    quotes = [dict(id=record["id"], quantity=2, code=code) for code in ("WINTER", "SPRING")] if app == "cart" else []
    writes = {"wrong": [dict(record, id="OTHER")], "duplicate": [record, record], "conflict": []}.get(fault, [record])
    visits = 2 if app == "calendar" else 1
    return dict(visits=visits, loads=visits, quotes=quotes, submitted=[record], writes=writes,
                reads=int(fault not in ("conflict", "postsave")), leaked=False, errors=[])
