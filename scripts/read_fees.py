"""
read_fees.py - reads the H-2A, H-2B and premium processing fees from USCIS's
own text: the G-1055 PDF, and the fee tables on the uscis.gov/g-1055 page.

No AI. Each amount is read next to its label, in the order USCIS prints them.
If a label, an amount or the order isn't as expected, it raises ValueError
instead of guessing. When USCIS changes its wording, change the labels here.
"""

from __future__ import annotations

import io
import re

from pypdf import PdfReader

from check_forms import lines_of, read_form

PDF_URL = "https://www.uscis.gov/sites/default/files/document/forms/g-1055.pdf"
PAGE_URL = "https://www.uscis.gov/g-1055"

FEE = r"\$(\d[\d,]*)(?![\d,.]*\d)"
ONLINE = r"\$\d[\d,]*"  # online fees are printed too, but these petitions are filed on paper

NAMED = "petitions? with named workers"
UNNAMED = "petitions? with unnamed workers"
SMALL = "filing as a Small Employer or Nonprofit"
REGULAR = "filing as a Regular Petitioner"
NONPROFIT = "filing as a Nonprofit"
SMALL_ONLY = r"filing as a Small Employer(?! or)"
FREE = r"\$0\b"  # the calculator tells nonprofits they pay no asylum fee
PREMIUM = "H-2B or R nonimmigrant"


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
    editions = set(re.findall(r"Form G-1055\s+Edition\s+(\d\d/\d\d/\d\d)", text))
    if len(editions) != 1:
        raise ValueError(f"expected one edition date but found {sorted(editions)}")

    def petition(visa, *fraud):
        row = ["Paper Filing:", FEE, "Online Filing:", ONLINE]
        return amounts(
            section(text, f"^ *I-129 - {visa} petitions", f"^ *I-129 - (?!{visa})"),
            f"{visa} {NAMED}", *row, SMALL, *row,
            f"{visa} {UNNAMED}", *row, SMALL, *row,
            "Additional Fees:", *fraud,
            "Asylum Program Fee", REGULAR, FEE, NONPROFIT, FREE, SMALL_ONLY, FEE,
        )

    (premium,) = amounts(
        section(text, PREMIUM, "Form I-|Form G-1055"),
        PREMIUM, "Paper Filing:", FEE, "Online Filing:", ONLINE,
    )
    h2b = petition("H-2B", "additional Fraud", FEE, "Prevention and Detection fee")
    return in_fees_json_shape(editions.pop(), premium, petition("H-2A"), h2b)


def read_pdf(data):
    # Layout mode keeps each amount on the same line as its label.
    return read_pdf_text("\n".join(p.extract_text(extraction_mode="layout") for p in PdfReader(io.BytesIO(data)).pages))


def read_page(get):
    """get(url) returns a page's HTML. Each form's fees are at ?topic_id=, and the page lists the ids."""
    page = get(PAGE_URL)
    ids = {form: number for number, form in re.findall(r'<option value="(\d+)" data-marker="([^"]+)"', page)}

    def table(form):
        if form not in ids:
            raise ValueError(f"{form} isn't in the list of forms")
        bodies = get(f"{PAGE_URL}?topic_id={ids[form]}").split('class="form-fee-body"')[1:]
        if len(bodies) != 1 or bodies[0].count("<table") != 1:
            raise ValueError(f"expected one fee table for {form}")
        return " ".join(lines_of(bodies[0].split("</table>")[0]))

    heads = ["Filing Category", "Paper Filing Fee", "Online Filing Fee"]

    def petition(visa, fraud=(), fraud_fee=(), fraud_online=()):
        row = [FEE, FEE, ONLINE, ONLINE]
        return amounts(
            table(f"i-129_{visa.lower()}"), *heads,
            f"{visa} {NAMED}", SMALL, *row,
            f"{visa} {UNNAMED}", SMALL, *row,
            "Additional Fees:", *fraud, "Asylum Program Fee", REGULAR, NONPROFIT, SMALL_ONLY,
            *fraud_fee, FEE, FREE, FEE, *fraud_online, ONLINE, ONLINE, ONLINE,
        )

    premium_table = table("i-907")
    amounts(premium_table[: premium_table.find("Form I-907 with")], *heads)
    (premium,) = amounts(section(premium_table, PREMIUM, "Form I-907 with"), PREMIUM, FEE, ONLINE)
    h2b = petition("H-2B", ["additional Fraud Prevention and Detection fee"], [FEE], [ONLINE])
    return in_fees_json_shape(read_form(page)["edition"], premium, petition("H-2A"), h2b)
