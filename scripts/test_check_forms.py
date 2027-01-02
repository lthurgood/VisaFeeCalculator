"""Run with: python scripts/test_check_forms.py"""

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import check_forms as c


def form(text):
    return f"<h2>x</h2><div>Edition Date</div><div><p>{text}</p></div><p>Last Reviewed/Updated:</p><p>12/01/2026</p>"


TAIL = '<span>.</span> You can find the edition date at the bottom of the page.'
CODES = [f"State {i}" for i in range(60)]


def office(name, states, city):
    return (
        "<td>" + "".join(f"<p>{s}</p>" for s in states) + f"</td><td><p>USCIS {name} Lockbox</p>"
        f"<p>U.S. Postal Service (USPS):</p><p>USCIS<br>Attn: X<br>P.O. Box 1<br>{city}</p>"
        f"<p>FedEx, UPS, and DHL deliveries:</p><p>USCIS<br>Attn: X (Box 1)<br>1 Main St.<br>{city}</p></td>"
    )


def page(first, second):
    return (
        f"<h3>{c.H2B_PREMIUM}</h3><p>File Your Form I-129 with Form I-907 at:</p>"
        + office("North", first, "Chicago, IL 60680") + office("South", second, "Phoenix, AZ 85036-1501")
        + "<h3>H-2B Petitions - Non-Premium</h3>"
    )


def fails(run):
    try:
        run()
    except Exception:
        return True
    return False


one = c.read_form(form("09/09/26" + TAIL))
assert (one["edition"], one["also_accepted"], one["prior_accepted"], one["note"]) == ("09/09/26", [], False, "")
assert one["page_updated"] == "12/01/2026"
assert c.read_form(form("02/06/26. We will also accept prior editions. You can find the edition date"))["prior_accepted"]
grace = c.read_form(form("09/14/26. Starting Jan. 7, 2027, we will accept only the 09/14/26 edition. Until then, you can also use the 09/17/18 and 05/23/18 editions."))
assert grace["also_accepted"] == ["09/17/18", "05/23/18"] and grace["note"].startswith("Starting Jan. 7")
assert fails(lambda: c.read_form("<p>Maintenance</p>"))
assert fails(lambda: c.read_form(form("See the form")))

good = page(CODES[:30], ["Arizona", *CODES[30:]])
read = c.read_addresses(good)
assert [o["name"] for o in read["offices"]] == ["USCIS North Lockbox", "USCIS South Lockbox"]
assert read["offices"][1]["states"][0] == "Arizona"
assert read["offices"][1]["courier"] == ["USCIS", "Attn: X (Box 1)", "1 Main St.", "Phoenix, AZ 85036-1501"]
assert fails(lambda: c.read_addresses(page(CODES[:30], CODES[30:])))
assert fails(lambda: c.read_addresses(page(["Arizona", *CODES[:30]], ["Arizona", *CODES[30:]])))

pages = {f"{c.SITE}/{f}": form("09/09/26" + TAIL) for f in c.FORMS} | {c.ADDRESSES: good}
first, changed, failed = c.check({}, pages.__getitem__)
assert not changed and not failed
# One page down: its last good value stays, and the rest still update.
pages[f"{c.SITE}/i-907"] = form("01/01/27" + TAIL)
del pages[f"{c.SITE}/i-129"]
second, changed, failed = c.check(first, pages.__getitem__)
assert [k for k, _ in changed] == ["i-907"] and [f[0] for f in failed] == ["i-129"]
assert second["forms"]["i-129"] == first["forms"]["i-129"]


# The whole check. A page that can't be read opens an issue only once its last good check is old.
c.RULES_PATH = Path(tempfile.mkdtemp()) / "filing-rules.json"
issues = []
c.open_issue = lambda title, body: issues.append((title, body))


def run(hours, pages):
    """Runs the check as if every page was last read this many hours ago."""
    time = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for rule in [*first["forms"].values(), first["h2b_premium"]]:
        rule["checked"] = time
    c.RULES_PATH.write_text(json.dumps(first))
    issues.clear()
    assert c.main(pages.__getitem__) == 0
    return json.loads(c.RULES_PATH.read_text()), [title for title, _ in issues]


pages = {f"{c.SITE}/{f}": form("09/09/26" + TAIL) for f in c.FORMS} | {c.ADDRESSES: good}
rules, titles = run(60, pages)
assert rules["status"] == "ok" and not titles
del pages[f"{c.SITE}/i-129"]
pages[c.ADDRESSES] = "<p>A new layout</p>"
rules, titles = run(24, pages)
assert rules["status"] == "check_failed" and rules["status_message"].startswith("i-129: ") and not titles
rules, titles = run(48, pages)
assert titles == [f"[Warning] Filing rules check: uscis.gov/{p} can't be read" for p in ("i-129", "i-129-addresses")]
assert rules["forms"]["i-129"] == first["forms"]["i-129"] and first["forms"]["i-129"]["checked"] in issues[0][1]
# A page that was never read counts as old.
del first["forms"]["i-129"]
assert run(1, pages)[1] == ["[Warning] Filing rules check: uscis.gov/i-129 can't be read"]
print("ok")
