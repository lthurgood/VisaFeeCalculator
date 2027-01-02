"""Run with: python scripts/test_check_fees.py (no network, no AI)"""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as Is

import requests

import ask_ai
import check_fees as c
import common
from read_fees import PAGE_URL, PDF_URL, read_page, read_pdf_text

os.environ.pop("ANTHROPIC_API_KEY", None)
HERE = Path(__file__).resolve().parent
TEXT = (HERE / "fixtures" / "g-1055.txt").read_text(encoding="utf-8")
PAGE = (HERE / "fixtures" / "g-1055-page.html").read_text(encoding="utf-8")
# The amounts in the saved text. fees.json will move on, these won't.
KNOWN = {
    "edition": "11/30/26",
    "pp_fee": 1780,
    "fees": {
        "h2a": {
            "named": {"large": {"filing": 1090, "asylum": 600}, "small": {"filing": 545, "asylum": 300}},
            "unnamed": {"large": {"filing": 530, "asylum": 600}, "small": {"filing": 460, "asylum": 300}},
        },
        "h2b": {
            "named": {
                "large": {"filing": 1080, "fraud": 150, "asylum": 600},
                "small": {"filing": 540, "fraud": 150, "asylum": 300},
            },
            "unnamed": {
                "large": {"filing": 580, "fraud": 150, "asylum": 600},
                "small": {"filing": 460, "fraud": 150, "asylum": 300},
            },
        },
    },
}


def site(page=PAGE):
    """Serves the saved page the way uscis.gov does."""
    def get(url):
        front, *topics = page.split("<!-- topic_id=")
        if url == PAGE_URL:
            return front
        return next(t for t in topics if t.startswith(url.split("topic_id=")[1]))
    return get


def swap(text, *pairs):
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


def refuses(read, *args):
    try:
        read(*args)
    except ValueError:
        return True
    return False


# The real text gives the right amounts, from both sources.
pdf_fees, pdf_words = read_pdf_text(TEXT)
page_fees, page_words = read_page(site())
assert pdf_fees == page_fees == KNOWN

# A changed amount is read as it is.
assert read_pdf_text(swap(TEXT, ("$1,780*", "$1,965*")))[0]["pp_fee"] == 1965
assert read_pdf_text(swap(TEXT, ("$1,080", "$1,200")))[0]["fees"]["h2b"]["named"]["large"]["filing"] == 1200
assert read_page(site(swap(PAGE, ("$1,090", "$2,000"))))[0]["fees"]["h2a"]["named"]["large"]["filing"] == 2000

# The wording leaves out amounts, the edition and where the lines break.
assert read_pdf_text(swap(TEXT, ("$1,080", "$12,200")).replace("11/30/26", "01/15/27").replace("  ", " \n "))[1] == pdf_words
assert read_page(site(swap(PAGE, ("$1,090", "$985"))))[1] == page_words
assert "(limited to 25 beneficiaries per petition)" in page_words["H-2B"] and "1,0" not in str([pdf_words, page_words])

# Anything out of place is refused, not guessed.
for bad in [
    swap(TEXT, ("$1,080", "Varies")),  # a missing amount
    swap(TEXT, ("$1,080", "$1,080 or $1,200")),  # an extra amount
    swap(TEXT, ("$1,080", "$1,080.50")),
    swap(TEXT, ("$1,780*", "$1,780* $1,900*")),
    swap(TEXT, ("$1,780*", "$1,7801")),  # a footnote number after the amount
    swap(TEXT, ("$150", "$1502")),
    swap(TEXT, ("$1,780*", "$1, 780*")),
    swap(TEXT, ("H-2B or R nonimmigrant", "R nonimmigrant        ")),  # a missing row
    swap(TEXT, ("If you are filing H-2B petition with unnamed workers.", "")),
    swap(TEXT, ("filing as a Small Employer or Nonprofit", "filing as a Small Business or Nonprofit")),  # a renamed label
    swap(TEXT, ("Asylum Program Fee", "Humanitarian Program Fee")),
    swap(TEXT, ("H-2A petition with named", "H-2A petition with @"), ("H-2A petition with unnamed", "H-2A petition with named"),
         ("H-2A petition with @", "H-2A petition with unnamed")),  # swapped rows
    swap(TEXT, ("Regular Petitioner", "@"), ("as a Nonprofit ", "as a Regular Petitioner "), ("as a @", "as a Nonprofit")),
    swap(TEXT, ("b. $0", "b. $100")),  # nonprofits no longer free
    swap(TEXT, ("Edition   11/30/26", "Edition   01/15/27")),  # two editions in one file
    swap(TEXT, ("I-129 - H-2B petitions        ", "I-129 - H-2C petitions        ")),
    "",
]:
    assert refuses(read_pdf_text, bad), bad[:300]
for bad in [
    swap(PAGE, ("<li>$1,090 plus additional fees<br><br>&nbsp;</li>", "")),
    swap(PAGE, ("$1,090 plus", "$1,090 or $1,200 plus")),
    swap(PAGE, ("H-2B or R nonimmigrant", "R nonimmigrant")),
    swap(PAGE, ("<td>$1,780*</td>", "<td>$1,780<sup>1</sup></td>")),
    swap(PAGE, ("<li>$1,090 plus", "<li>$1,090<sup>2</sup> plus")),
    swap(PAGE, ("$150<br>", "$150<sup>2</sup><br>")),
    swap(PAGE, ("<td>$1,780*</td><td>$1,780*</td>", "<td>$1,780*</td><td>$1,780*</td><td>$9*</td>")),
    swap(PAGE, ("Regular Petitioner", "Large Petitioner")),
    swap(PAGE, ("with named workers", "with @"), ("with unnamed workers", "with named workers"), ("with @", "with unnamed workers")),
    swap(PAGE, ("Paper Filing Fee", "@"), ("Online Filing Fee", "Paper Filing Fee"), ("@", "Online Filing Fee")),  # swapped columns
    swap(PAGE, ('data-marker="i-907"', 'data-marker="i-908"')),
    swap(PAGE, ("</table></div>", "</table><table></table></div>")),
    "<p>Maintenance</p>",
]:
    assert refuses(read_page, site(bad)), bad[:300]


# The whole check, with its files in a temporary folder and its issues in a list.
folder = Path(tempfile.mkdtemp())
c.FEES_PATH, c.STATE_PATH = folder / "fees.json", folder / "state.json"
c.read_pdf = lambda data: read_pdf_text(data[4:].decode())
issues = []
c.open_issue = lambda title, body: issues.append((title, body() if callable(body) else body))
START = {
    "edition": "11/30/26", "verified": "2026-12-02", "source": PAGE_URL, "pp_fee": 1780, "fees": KNOWN["fees"],
    "last_checked": "2027-01-01T00:00:00Z", "status": "ok", "status_message": "",
}


def start():
    issues.clear()
    c.FEES_PATH.write_text(json.dumps(START))
    c.STATE_PATH.write_text("{}")


def run(text=TEXT, page=PAGE, accept=False, down=()):
    def get(url):
        if url in down:
            raise requests.ConnectionError("403")
        return b"%PDF" + text.encode() if url == PDF_URL else site(page)(url).encode()
    code = c.main(accept=accept, get=get)
    return code, json.loads(c.FEES_PATH.read_text())


def same_amounts(fees):
    return fees["fees"] == START["fees"] and fees["pp_fee"] == START["pp_fee"]


NEW = (swap(TEXT, ("$1,080", "$1,200")), swap(PAGE, ("$1,080", "$1,200")))
NEWER = (swap(TEXT, ("$1,080", "$1,300")), swap(PAGE, ("$1,080", "$1,300")))
EDITION = (TEXT.replace("11/30/26", "01/15/27"), PAGE.replace("11/30/26", "01/15/27"))

# Nothing new: only last_checked moves, and the file keeps its shape.
start()
code, fees = run()
assert code == 0 and not issues and {**fees, "last_checked": START["last_checked"]} == START and list(fees) == list(START)
assert fees["last_checked"] > START["last_checked"]

# A new edition with the same amounts is saved by itself.
code, fees = run(*EDITION)
assert fees["edition"] == "01/15/27" and fees["status"] == "ok" and same_amounts(fees) and not issues
assert fees["verified"] > START["verified"]

# A changed amount waits for a person. Ticking the box saves it.
start()
code, fees = run(*NEW)
assert code == 0 and fees["status"] == "changes_detected" and same_amounts(fees)
assert len(issues) == 1 and "| $1,080 | $1,200 |" in issues[0][1]
first_seen = fees["changed_at"] = "2027-01-01T00:00:00Z"
c.FEES_PATH.write_text(json.dumps(fees))
assert run(*NEW)[1]["changed_at"] == first_seen and issues[-1][0].endswith("(found 2027-01-01 00:00 UTC)")
code, fees = run(*NEW, accept=True)
assert code == 0 and fees["status"] == "ok" and "changed_at" not in fees and list(fees) == list(START)
assert fees["fees"]["h2b"]["named"]["large"]["filing"] == 1200 and fees["verified"] > START["verified"]
datetime.strptime(fees["verified"], "%Y-%m-%d")

# The box refuses amounts no issue has shown, and anything uncertain.
start()
run(*NEW)
code, fees = run(*NEWER, accept=True)
assert code == 1 and same_amounts(fees) and fees["status"] == "changes_detected" and "$1,300" in issues[-1][1]
assert fees["changed_at"] > first_seen
for unsure in [
    {"text": NEW[0]},  # only the PDF changed
    {"text": "", "page": NEW[1]},
    {"text": NEW[0], "page": "<p>Maintenance</p>"},
    {"text": NEW[0], "page": NEW[1], "down": [PDF_URL]},
]:
    start()
    run(*NEW)
    code, fees = run(**unsure, accept=True)
    assert code == 1 and same_amounts(fees) and fees["status"] == "changes_detected", unsure
    assert "changed_at" in fees and fees["status_message"] and issues[-1][0].startswith("[Warning]")

# The first run only saves the wording. New wording then opens one issue, with the same amounts.
start()
run()
assert not issues and c.remembered()["wording"] == {c.PDF: pdf_words, c.PAGE: page_words}
for old, new, shown in [
    ("limited to 25 beneficiaries", "limited to 10 beneficiaries", "limited to 10 beneficiaries"),
    ("Additional Fees:", "Additional Fees: Visa Integrity Fee: Varies", "+ Visa Integrity Fee:"),
    ("$1,080", "$1,080 per beneficiary", "$# per beneficiary"),
]:
    start()
    run()
    other = (swap(TEXT, (old, new)), swap(PAGE, (old, new)))
    code, fees = run(*other)
    assert code == 0 and fees["status"] == "ok" and same_amounts(fees) and len(issues) == 1, new
    title, body = issues[0]
    assert title.startswith("[Alert] Fee Check: USCIS changed the wording") and body.count("```diff") == 2
    assert shown in body and "\n- " in body and "\n+ " in body
    run(*other)
    assert len(issues) == 1, "told once"

# When GitHub refuses an issue, the run fails, nothing becomes acceptable, and the next run tries again.
def refused(title, body):
    raise RuntimeError("403")


for what in [NEW, (swap(TEXT, ("limited to 25", "limited to 10")), PAGE)]:
    start()
    run()
    opened, before, c.open_issue = c.open_issue, c.remembered(), refused
    try:
        run(*what)
        raise SystemExit("the run should fail")
    except RuntimeError:
        pass
    c.open_issue = opened
    fees = json.loads(c.FEES_PATH.read_text())
    assert fees["status"] == ("changes_detected" if what is NEW else "ok") and same_amounts(fees)
    assert c.remembered() == before
    code, fees = run(*what, accept=True)
    assert code == (1 if what is NEW else 0) and same_amounts(fees) and len(issues) == 1
code, fees = run(*NEW)
assert run(*NEW, accept=True)[0] == 0


# The real open_issue, with a stand-in for GitHub.
def github(titles, listing=200, creating=201):
    asked = []

    def get(*_, **__):
        answer = requests.Response()
        answer.status_code, answer._content = listing, json.dumps([{"title": t, "html_url": "x"} for t in titles]).encode()
        return answer

    def post(*_, json, **__):
        asked.append(json["title"])
        return Is(status_code=creating, text="refused", json=lambda: {"html_url": "x"})

    common.requests = Is(get=get, post=post)
    os.environ.update(GITHUB_TOKEN="test", GITHUB_REPOSITORY="a/b")
    try:
        common.open_issue("new", "body")
        return asked
    except (RuntimeError, requests.HTTPError):
        return "failed"
    finally:
        common.requests = requests
        del os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"]


assert github(["old"]) == ["new"] and github(["old", "new"]) == []
assert github([], creating=403) == "failed" and github([], listing=500) == "failed"

# Fees fixed by hand in fees.json clear the alert.
start()
run(*NEW)
c.FEES_PATH.write_text(json.dumps({**json.loads(c.FEES_PATH.read_text()), **read_pdf_text(NEW[0])[0]}))
code, fees = run(*NEW)
assert fees["status"] == "ok" and "changed_at" not in fees and fees["verified"] > START["verified"]

# A failed download keeps the last good amounts, asks no AI, and recovers.
start()
c.suggest = lambda *_: 1 / 0
code, fees = run(down=[PDF_URL, PAGE_URL])
assert code == 0 and fees["status"] == "check_failed" and same_amounts(fees) and len(issues) == 1
assert run()[1]["status"] == "ok"

# An AI answer only goes into the issue.
start()
c.suggest = lambda pdf, names: ("some-model", {"pp_fee": "$9,999"})
code, fees = run(text="")
assert fees["status"] == "check_failed" and same_amounts(fees) and "| $1,780 | - | $1,780 | $9,999 |" in issues[0][1]


# The AI backup: newest model that can do the job, and no model is no problem.
def model(name, line, day, pdf=True):
    able = Is(pdf_input=Is(supported=pdf), structured_outputs=Is(supported=True))
    return Is(id=name, line=line, created_at=day, capabilities=able)


class Claude:
    def __init__(self, models, said="{}", stop="end_turn"):
        self.models = Is(list=lambda lifecycle: models)
        self.messages, self.said, self.stop, self.calls = self, said, stop, []

    def stream(self, **ask):
        self.calls.append(ask["model"])
        return self

    def __enter__(self):
        if self.calls[-1] == "retired":
            raise RuntimeError("404 model not found")
        return self

    def __exit__(self, *_):
        pass

    def get_final_message(self):
        return Is(stop_reason=self.stop, content=[Is(type="text", text=self.said)])


def suggest(client):
    ask_ai.connect = lambda: client
    return ask_ai.suggest(b"%PDF", ["edition", "pp_fee"])


good = '{"edition": "11/30/26", "pp_fee": "$1,780"}'
assert suggest(Claude([model("x", "opus", 1)], good)) == ("because no AI key is set", {})
os.environ["ANTHROPIC_API_KEY"] = "test"
mix = Claude([model("new", "haiku", 3), model("old", "opus", 1), model("best", "opus", 2), model("blind", "opus", 4, False)], good)
assert suggest(mix) == ("best", {"edition": "11/30/26", "pp_fee": "$1,780"}) and mix.calls == ["best"]
assert suggest(Claude([model("only", "nova", 1)], good))[0] == "only"
assert suggest(Claude([model("only", "nova", 1)], '{"edition": "@someone", "pp_fee": "$5"}'))[1]["edition"] == "not found"
for broken in [
    Claude([]),
    Claude([model("retired", "opus", 1)], good),
    Claude([model("x", "opus", 1)], "not json"),
    Claude([model("x", "opus", 1)], good, stop="refusal"),
]:
    assert suggest(broken)[1] == {}
ask_ai.connect = lambda: 1 / 0
assert ask_ai.suggest(b"%PDF", ["edition"])[1] == {}
print("ok")
