"""
read_fees.py - reads the H-2A, H-2B and premium processing fees from USCIS's
own text: the G-1055 PDF, and the fee tables on the uscis.gov/g-1055 page.

No AI. Each amount is read next to its label, in the order USCIS prints them.
If a label, an amount or the order isn't as expected, it raises ValueError
instead of guessing. When USCIS changes its wording, change the labels here.

New text without an amount doesn't stop it, so the readers also return the
wording of each fee section. check_fees.py compares that with the last run.
"""

from __future__ import annotations

import io
import re

from pypdf import PdfReader

from check_forms import lines_of, read_form

PDF_URL = "https://www.uscis.gov/sites/default/files/document/forms/g-1055.pdf"
PAGE_URL = "https://www.uscis.gov/g-1055"

# Commas must be in the right places. $1,780 with a footnote 1 comes out as $1,7801.
FEE = r"\$(\d{1,3}(?:,\d{3})*)(?![\d,.]*\d|,)"
ONLINE = r"\$\d[\d,]*"  # online fees are printed too, but these petitions are filed on paper

NAMED = "petitions? with named workers"
UNNAMED = "petitions? with unnamed workers"
SMALL = "filing as a Small Employer or Nonprofit"
REGULAR = "filing as a Regular Petitioner"
NONPROFIT = "filing as a Nonprofit"
SMALL_ONLY = r"filing as a Small Employer(?! or)"
FREE = r"\$0\b"  # the calculator tells nonprofits they pay no asylum fee
PREMIUM = "H-2B or R nonimmigrant"
PAGE_BREAK = r"Form G-1055\s+Edition\s+\S+\s+Form Number and Title\s+Filing Category\s+Fee\(s\)"


def amounts(text, *expected):
    """The fees in text, which must hold exactly these labels and amounts, in this order."""
    at, found = 0, []
    for piece in expected:
        # [^$] so that no amount is ever skipped on the way to the next label.
        hit = re.compile(r"[^$]*?" + piece, re.S).match(text, at)
        if not hit:
            want = "an amount" if piece.startswith(r"\$") else f"'{piece}'"
            seen = " ".join(text[at : at + 300].split())[:80]
            raise ValueError(f"expected {want} but found '{seen}'")
        at = hit.end()
        found += [int(x.replace(",", "")) for x in hit.groups()]
    if "$" in text[at:]:
        raise ValueError("there are more amounts than expected")
    return found


def section(text, start, end):
    found = re.findall(rf"{start}.*?(?={end})", text, re.S | re.M)
    if len(found) != 1:
        raise ValueError(f"'{start.strip('^ *')}' is there {len(found)} times, not once")
    return found[0]


def wording(text):
    """The text as short lines, without amounts, spacing or page breaks."""
    text = " ".join(re.sub(PAGE_BREAK, " ", text).split())
    return re.split(r"(?<=\w\w[.:;)]) ", re.sub(r"\$[\d,.]*\d", "$#", text))


def in_fees_json_shape(edition, premium, h2a, h2b):
    def block(named, named_small, unnamed, unnamed_small, *rest):
        *fraud, asylum, asylum_small = rest

        def size(filing, asylum):
            return {"filing": filing, **({"fraud": fraud[0]} if fraud else {}), "asylum": asylum}

        return {
            "named": {"large": size(named, asylum), "small": size(named_small, asylum_small)},
            "unnamed": {"large": size(unnamed, asylum), "small": size(unnamed_small, asylum_small)},
        }

    return {"edition": edition, "pp_fee": premium, "fees": {"h2a": block(*h2a), "h2b": block(*h2b)}}


def read_pdf_text(text):
    """The fees, and the wording of each fee section."""
    editions = set(re.findall(r"Form G-1055\s+Edition\s+(\d\d/\d\d/\d\d)", text))
    if len(editions) != 1:
        raise ValueError(f"expected one edition date but found {sorted(editions)}")
    parts = {visa: section(text, f"^ *I-129 - {visa} petitions", f"^ *I-129 - (?!{visa})") for visa in ("H-2A", "H-2B")}
    parts["I-907"] = section(text, PREMIUM, "Form I-|Form G-1055")

    def petition(visa, *fraud):
        row = ["Paper Filing:", FEE, "Online Filing:", ONLINE]
        return amounts(
            parts[visa],
            f"{visa} {NAMED}", *row, SMALL, *row,
            f"{visa} {UNNAMED}", *row, SMALL, *row,
            "Additional Fees:", *fraud,
            "Asylum Program Fee", REGULAR, FEE, NONPROFIT, FREE, SMALL_ONLY, FEE,
        )

    (premium,) = amounts(parts["I-907"], PREMIUM, "Paper Filing:", FEE, "Online Filing:", ONLINE)
    h2b = petition("H-2B", "additional Fraud", FEE, "Prevention and Detection fee")
    fees = in_fees_json_shape(editions.pop(), premium, petition("H-2A"), h2b)
    return fees, {name: wording(part) for name, part in parts.items()}


def read_pdf(data):
    # Layout mode keeps each amount on the same line as its label.
    return read_pdf_text("\n".join(p.extract_text(extraction_mode="layout") for p in PdfReader(io.BytesIO(data)).pages))


def read_page(get):
    """The same from the web page. get(url) returns a page's HTML.

    Each form's fees are at ?topic_id=, and the page lists the ids.
    """
    page = get(PAGE_URL)
    ids = {form: number for number, form in re.findall(r'<option value="(\d+)" data-marker="([^"]+)"', page)}

    def table(form):
        if form not in ids:
            raise ValueError(f"{form} isn't in the list of forms")
        bodies = re.split(r'class="form-fee-body"[^>]*>', get(f"{PAGE_URL}?topic_id={ids[form]}"))[1:]
        if len(bodies) != 1 or bodies[0].count("<table") != 1:
            raise ValueError(f"expected one fee table for {form}")
        return " ".join(lines_of(bodies[0].split("</table>")[0]))

    heads = ["Filing Category", "Paper Filing Fee", "Online Filing Fee"]
    premium_table = table("i-907")
    parts = {
        "H-2A": table("i-129_h-2a"),
        "H-2B": table("i-129_h-2b"),
        "I-907": section(premium_table, PREMIUM, "Form I-907 with"),
    }

    def petition(visa, fraud=(), fraud_fee=(), fraud_online=()):
        row = [FEE, FEE, ONLINE, ONLINE]
        return amounts(
            parts[visa], *heads,
            f"{visa} {NAMED}", SMALL, *row,
            f"{visa} {UNNAMED}", SMALL, *row,
            "Additional Fees:", *fraud, "Asylum Program Fee", REGULAR, NONPROFIT, SMALL_ONLY,
            *fraud_fee, FEE, FREE, FEE, *fraud_online, ONLINE, ONLINE, ONLINE,
        )

    amounts(premium_table[: premium_table.find("Form I-907 with")], *heads)
    (premium,) = amounts(parts["I-907"], PREMIUM, FEE, ONLINE)
    h2b = petition("H-2B", ["additional Fraud Prevention and Detection fee"], [FEE], [ONLINE])
    fees = in_fees_json_shape(read_form(page)["edition"], premium, petition("H-2A"), h2b)
    return fees, {name: wording(part) for name, part in parts.items()}
