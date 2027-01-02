"""Run with: python scripts/test_check_forms.py"""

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
assert [k for k, _ in changed] == ["i-907"] and len(failed) == 1 and failed[0].startswith("i-129")
assert second["forms"]["i-129"] == first["forms"]["i-129"]
print("ok")
