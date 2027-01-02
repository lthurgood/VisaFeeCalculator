#!/usr/bin/env python3
"""
check_fees.py - checks fees.json against USCIS once a day, without AI.

  1. Read the fees from two USCIS sources: the G-1055 PDF and the fee tables
     on uscis.gov/g-1055 (see read_fees.py).
  2. Both read, and they agree:
       - same amounts as fees.json: status ok. A new edition date is saved.
       - other amounts: status changes_detected, and an issue asks a person to
         confirm. Running with --accept-new-fees then saves them.
     New wording around the fees opens an issue too, even if no amount changed.
  3. Otherwise nothing is guessed. fees.json keeps its amounts, the status says
     what went wrong, and an issue asks a person to look. Only then is a Claude
     model asked for a suggestion to put in the issue (see ask_ai.py).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from difflib import ndiff
from pathlib import Path

import requests

from ask_ai import suggest
from common import download, now_utc_iso, now_utc_str, open_issue
from read_fees import PAGE_URL, PDF_URL, read_page, read_pdf

REPO_ROOT = Path(__file__).resolve().parent.parent
FEES_PATH = REPO_ROOT / "fees.json"
STATE_PATH = REPO_ROOT / ".fee_check_state.json"
PDF, PAGE = "the G-1055 PDF", "the fee page"

FEE_PATHS = [
    ("pp_fee",),
    ("fees", "h2a", "named",   "large", "filing"),
    ("fees", "h2a", "named",   "large", "asylum"),
    ("fees", "h2a", "named",   "small", "filing"),
    ("fees", "h2a", "named",   "small", "asylum"),
    ("fees", "h2a", "unnamed", "large", "filing"),
    ("fees", "h2a", "unnamed", "large", "asylum"),
    ("fees", "h2a", "unnamed", "small", "filing"),
    ("fees", "h2a", "unnamed", "small", "asylum"),
    ("fees", "h2b", "named",   "large", "filing"),
    ("fees", "h2b", "named",   "large", "fraud"),
    ("fees", "h2b", "named",   "large", "asylum"),
    ("fees", "h2b", "named",   "small", "filing"),
    ("fees", "h2b", "named",   "small", "fraud"),
    ("fees", "h2b", "named",   "small", "asylum"),
    ("fees", "h2b", "unnamed", "large", "filing"),
    ("fees", "h2b", "unnamed", "large", "fraud"),
    ("fees", "h2b", "unnamed", "large", "asylum"),
    ("fees", "h2b", "unnamed", "small", "filing"),
    ("fees", "h2b", "unnamed", "small", "fraud"),
    ("fees", "h2b", "unnamed", "small", "asylum"),
]

WORDS = {
    "edition": "edition", "pp_fee": "I-907 premium processing", "h2a": "H-2A", "h2b": "H-2B",
    "named": "named workers", "unnamed": "unnamed workers",
    "large": "regular employer", "small": "small employer",
    "filing": "filing fee", "fraud": "fraud fee", "asylum": "asylum fee",
}


def _get_path(d, path):
    cur = d
    for k in path:
        cur = cur[k]
    return cur


def label(path):
    return ", ".join(WORDS[k] for k in path if k != "fees")


def changed_paths(current, found):
    return [p for p in FEE_PATHS if _get_path(current, p) != _get_path(found, p)]


def read_sources(get):
    """The fees and wording in each source, what went wrong, and the PDF if it arrived."""
    found, words, problems, pdf = {}, {}, {}, None
    try:
        pdf = get(PDF_URL)
        if not pdf.startswith(b"%PDF"):
            raise requests.RequestException("USCIS sent something that isn't a PDF")
        found[PDF], words[PDF] = read_pdf(pdf)
    except Exception as e:  # a bad PDF must not hide what the page says
        problems[PDF] = e
    try:
        found[PAGE], words[PAGE] = read_page(lambda url: get(url).decode("utf-8"))
    except Exception as e:
        problems[PAGE] = e
    return found, words, problems, pdf


def remembered():
    """waiting: the new amounts an issue has shown. wording: the text around the fees at the last run."""
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    return {"waiting": state.get("waiting"), "wording": state.get("wording")}


def remember(**what):
    state = {**remembered(), **what}
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def save(current, status, message="", new_amounts=False):
    current["last_checked"] = now_utc_iso()
    current["status"] = status
    current["status_message"] = message
    # When the fees last changed without anyone confirming the new amounts.
    if status == "ok":
        current.pop("changed_at", None)
    elif status == "changes_detected" and (new_amounts or "changed_at" not in current):
        current["changed_at"] = now_utc_iso()
    FEES_PATH.write_text(json.dumps(current, indent=2) + "\n")
    if status == "ok":
        remember(waiting=None)


def dollars(value):
    return f"${value:,}" if isinstance(value, int) else str(value)


def changes_body(current, found):
    rows = "\n".join(
        f"| {label(p)} | {dollars(_get_path(current, p))} | {dollars(_get_path(found, p))} |"
        for p in changed_paths(current, found)
    )
    actions = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/workflows/check-fees.yml"
    return (
        f"## USCIS changed its fees\n\n"
        f"The G-1055 PDF and the USCIS fee page both show these amounts "
        f"(edition {found['edition']}). The calculator still uses the old ones.\n\n"
        f"| Fee | Now in `fees.json` | USCIS |\n|---|---|---|\n{rows}\n\n"
        f"## To accept them\n\n"
        f"1. Compare the table with the G-1055: {PDF_URL}\n"
        f"2. Open {actions} and choose **Run workflow**.\n"
        f"3. Tick **Accept the new fees** and run it.\n"
        f"4. Close this issue.\n\n---\n_Detected: {now_utc_str()}_"
    )


def unsure_body(current, found, message, pdf):
    names = {".".join(k for k in p if k != "fees"): p for p in [("edition",), *FEE_PATHS]}
    who, said = suggest(pdf, names) if pdf else ("because USCIS couldn't be reached", {})

    def row(name, path):
        now = dollars(_get_path(current, path))
        cells = [now, *(dollars(_get_path(found[s], path)) if s in found else "-" for s in (PDF, PAGE)), said.get(name, "-")]
        bold = "**" if set(cells) - {now, "-", "not found"} else ""
        return f"| {bold}{label(path)}{bold} | {' | '.join(cells)} |"

    rows = "\n".join(row(name, path) for name, path in names.items())
    source = f"from `{who}`. It can be wrong" if said else f"none, {who}"
    return (
        f"## The fees need a person to look\n\n{message}\n\n"
        f"Nothing was changed. `fees.json` keeps its last good amounts.\n\n"
        f"| Fee | Now in `fees.json` | PDF | USCIS page | AI suggestion |\n|---|---|---|---|---|\n{rows}\n\n"
        f"Rows in bold differ. AI suggestion: {source}.\n\n"
        f"## What to do\n\n"
        f"1. Compare `fees.json` with the G-1055: {PDF_URL} and {PAGE_URL}\n"
        f"2. If an amount changed, edit it in `fees.json`, with the edition and the `verified` date.\n"
        f"3. If this is still here tomorrow, USCIS probably changed its wording or layout. "
        f"The labels in `scripts/read_fees.py` then need an update.\n"
        f"4. Close this issue once the check is ok again.\n\n---\n_Checked: {now_utc_str()}_"
    )


def report_unsure(current, found, problems, pdf):
    offline = any(isinstance(e, requests.RequestException) for e in problems.values())
    if offline:
        title = "[Warning] Fee Check: USCIS couldn't be reached"
    elif problems:
        title = "[Warning] Fee Check: the USCIS fees couldn't be read"
    else:
        title = "[Warning] Fee Check: the USCIS PDF and fee page don't agree"
    message = " ".join(f"Couldn't read {name}: {e}."[:300] for name, e in problems.items())
    message = message or "The G-1055 PDF and the USCIS fee page show different amounts or editions."
    moved = any(changed_paths(current, f) for f in found.values())
    save(current, "changes_detected" if moved else "check_failed", message)
    print(f"{title}\n{message}")
    # When USCIS is offline there is nothing for a model to help with.
    open_issue(title, lambda: unsure_body(current, found, message, None if offline else pdf))


def wording_changes(old, new):
    """The old and new wording of each fee section that changed."""
    blocks = []
    for source, parts in new.items():
        for part, lines in parts.items():
            before = old.get(source, {}).get(part, [])
            if lines != before:
                diff = "\n".join(x for x in ndiff(before, lines) if not x.startswith("?"))
                blocks.append(f"### {part}, in {source}\n\n```diff\n{diff}\n```")
    return "\n\n".join(blocks)


def report_wording(words):
    """New text can mean a new fee or a new limit without any amount changing."""
    old = remembered()["wording"]
    if words == old:
        return
    if old:  # the first run has nothing to compare with
        open_issue(
            f"[Alert] Fee Check: USCIS changed the wording around its fees (found {now_utc_str()})",
            f"## USCIS changed the wording around its fees\n\n"
            f"The amounts could still be read. But new text can mean a new fee, or a new limit on "
            f"workers in one petition. The calculator wouldn't know about either.\n\n"
            f"Lines with `-` are the old wording and lines with `+` are the new. `$#` stands for an amount.\n\n"
            f"{wording_changes(old, words)}\n\n"
            f"## What to do\n\n"
            f"1. Compare with the G-1055: {PDF_URL} and {PAGE_URL}\n"
            f"2. If it changes what an employer pays, the calculator in `index.html` needs an update.\n"
            f"3. Close this issue.\n\n---\n_Detected: {now_utc_str()}_",
        )
    remember(wording=words)


def main(accept=False, get=download):
    current = json.loads(FEES_PATH.read_text())
    found, words, problems, pdf = read_sources(get)

    if problems or found[PDF] != found[PAGE]:
        report_unsure(current, found, problems, pdf)
        if accept:
            print("::error::Nothing was accepted, because the new fees couldn't be read for certain.")
        return 1 if accept else 0

    new = found[PDF]
    changed = changed_paths(current, new)
    amounts = {"pp_fee": new["pp_fee"], "fees": new["fees"]}
    seen = amounts == remembered()["waiting"]
    if changed and not (accept and seen):
        save(current, "changes_detected", f"{len(changed)} fee change(s) waiting for a person to confirm.", new_amounts=not seen)
        # The time keeps a second change from being skipped as a repeat of the first.
        found_at = current["changed_at"][:16].replace("T", " ")
        open_issue(f"[Alert] Fee Check: USCIS changed its fees (found {found_at} UTC)", changes_body(current, new))
        # Only now, so that amounts no issue has shown can't be accepted.
        remember(waiting=amounts)
        report_wording(words)
        if accept:
            print("::error::Nothing was accepted. These amounts weren't in an issue yet. Check the new issue, then run this again.")
        return 1 if accept else 0

    message = ""
    if changed:
        print(f"Accepted {len(changed)} new fee(s).")
    elif new["edition"] != current["edition"]:
        message = f"Edition auto-updated {current['edition']} -> {new['edition']}; fees unchanged."
    # verified is when the file last changed or was confirmed, not each day's check.
    # The app compares it with amounts an admin typed in.
    if changed or message or "changed_at" in current:
        current["verified"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    current.update(new)
    save(current, "ok", message)
    print(f"OK. Edition {new['edition']}. {message}")
    report_wording(words)
    return 0


if __name__ == "__main__":
    sys.exit(main(accept="--accept-new-fees" in sys.argv))
