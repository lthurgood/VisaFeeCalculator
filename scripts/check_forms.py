#!/usr/bin/env python3
"""
check_forms.py - reads which form editions USCIS accepts, and where H-2B
petitions with premium processing are mailed, and writes filing-rules.json.

No AI and no cost: USCIS lists both as plain text on its form pages. Anything
that can't be read keeps its last good value, and the status says what failed.
A change opens an issue.
"""

from __future__ import annotations

import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

import requests

from check_fees import HTTP_TIMEOUT, now_utc_iso, now_utc_str, open_issue

RULES_PATH = Path(__file__).resolve().parent.parent / "filing-rules.json"
SITE = "https://www.uscis.gov"
FORMS = ["i-129", "i-907", "g-1450", "g-1650", "g-28", "i-140"]
ADDRESSES = f"{SITE}/i-129-addresses"
H2B_PREMIUM = "H-2B Petitions - With a Concurrent Request for Premium Processing"

EDITION = re.compile(r"\b\d{2}/\d{2}/\d{2}\b(?!\d)")
CITY_LINE = re.compile(r"^.+, [A-Z]{2} \d{5}(-\d{4})?$")


class Text(HTMLParser):
    """The page's visible text, one item for each block of it."""

    BLOCKS = {
        "p", "div", "li", "br", "td", "th", "tr", "h1", "h2", "h3", "h4", "h5",
        "ul", "ol", "table", "section", "button", "dt", "dd",
    }

    def __init__(self):
        super().__init__()
        self.lines, self.now, self.hidden = [], "", 0

    def flush(self):
        line = re.sub(r"\s+", " ", self.now).strip()
        if line:
            self.lines.append(line)
        self.now = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        if tag in self.BLOCKS:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden -= 1
        if tag in self.BLOCKS:
            self.flush()

    def handle_data(self, data):
        if not self.hidden:
            self.now += data


def lines_of(page):
    reader = Text()
    reader.feed(page)
    reader.flush()
    return reader.lines


def updated_on(lines):
    for i, line in enumerate(lines):
        if line.startswith("Last Reviewed/Updated"):
            found = re.search(r"\d{2}/\d{2}/\d{4}", " ".join(lines[i : i + 2]))
            return found.group(0) if found else None
    return None


def read_form(page):
    """The edition USCIS takes now, and its sentence about any others."""
    lines = lines_of(page)
    at = lines.index("Edition Date")
    said = lines[at + 1]
    editions = EDITION.findall(said)
    if not editions or not said.startswith(editions[0]):
        raise ValueError("the edition date isn't where it used to be")
    note = re.sub(r"^\d{2}/\d{2}/\d{2}\s*\.?\s*", "", said)
    note = re.sub(r"\s*You can find the edition date.*$", "", note).strip()
    return {
        "edition": editions[0],
        "also_accepted": [e for e in dict.fromkeys(editions[1:]) if e != editions[0]],
        "prior_accepted": "accept prior editions" in note.lower(),
        "note": note,
        "page_updated": updated_on(lines),
    }


def read_block(lines, heading):
    """The address lines under a heading, down to the city."""
    at = lines.index(heading)
    for end in range(at + 1, min(at + 8, len(lines))):
        if CITY_LINE.match(lines[end]):
            return lines[at + 1 : end + 1]
    raise ValueError(f"no address under '{heading}'")


def read_addresses(page):
    lines = lines_of(page)
    start = lines.index(H2B_PREMIUM)
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("H-2B Petitions -"))
    section = lines[start:end]
    at = next(i for i, x in enumerate(section) if x.startswith("File Your Form I-129")) + 1
    offices = []
    while at < len(section):
        name = next((i for i in range(at, len(section)) if "Lockbox" in section[i]), None)
        if name is None:
            break
        rest = section[name:]
        courier = read_block(rest, "FedEx, UPS, and DHL deliveries:")
        offices.append({
            "name": section[name],
            "states": section[at:name],
            "usps": read_block(rest, "U.S. Postal Service (USPS):"),
            "courier": courier,
        })
        at = name + rest.index(courier[-1], rest.index("FedEx, UPS, and DHL deliveries:")) + 1
    states = [s for o in offices for s in o["states"]]
    if len(offices) < 1 or len(states) != len(set(states)) or len(states) < 50:
        raise ValueError("the list of states doesn't add up")
    if "Arizona" not in states:
        raise ValueError("Arizona isn't listed")
    notices = [x for x in lines if "grace period" in x.lower() or "changed the filing location" in x.lower()]
    return {"offices": offices, "notices": notices[:3], "page_updated": updated_on(lines)}


def fetch(url):
    for attempt in range(3):
        try:
            r = requests.get(
                url, timeout=HTTP_TIMEOUT,
                headers={"User-Agent": "VisaFeeCalculator-FeeChecker/3.0"},
            )
            r.raise_for_status()
            return r.text
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def check(old, get=fetch):
    """Returns the new rules, what changed, and what couldn't be read."""
    new = {"forms": dict(old.get("forms", {})), "h2b_premium": old.get("h2b_premium")}
    changed, failed = [], []
    jobs = [(f, f"{SITE}/{f}", read_form) for f in FORMS]
    jobs.append(("h2b_premium", ADDRESSES, read_addresses))
    for key, url, read in jobs:
        try:
            found = {**read(get(url)), "source": url}
        except Exception as e:  # one bad page must not hide the others
            failed.append(f"{key}: {type(e).__name__}: {e}"[:200])
            continue
        before = new["h2b_premium"] if key == "h2b_premium" else new["forms"].get(key)
        found["checked"] = now_utc_iso()
        if before:
            same = all(before.get(k) == v for k, v in found.items() if k not in ("checked", "page_updated"))
            if not same:
                changed.append((key, url))
        if key == "h2b_premium":
            new[key] = found
        else:
            new["forms"][key] = found
    return new, changed, failed


def main():
    old = json.loads(RULES_PATH.read_text()) if RULES_PATH.exists() else {}
    new, changed, failed = check(old)
    rules = {
        "last_checked": now_utc_iso(),
        "status": "check_failed" if failed else "ok",
        "status_message": "; ".join(failed),
        **new,
    }
    RULES_PATH.write_text(json.dumps(rules, indent=2, ensure_ascii=False) + "\n")
    print(f"status {rules['status']}; changed {[k for k, _ in changed]}; failed {failed}")
    if changed:
        rows = "\n".join(f"- `{key}`: {url}" for key, url in changed)
        open_issue(
            f"[Alert] USCIS changed its filing rules: {', '.join(k for k, _ in changed)}",
            f"## USCIS changed a form edition or a mailing address\n\n{rows}\n\n"
            f"`filing-rules.json` already has the new text. If an edition changed, the app "
            f"needs the new blank form before staff can print it.\n\n---\n_Detected: {now_utc_str()}_",
        )
    if len(failed) == len(FORMS) + 1:
        open_issue(
            "[Warning] Filing rules check: no USCIS page could be read",
            f"## USCIS pages couldn't be read\n\nCheck {SITE}/i-129 by hand.\n\n---\n_Checked: {now_utc_str()}_",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
