"""
ask_ai.py - a backup for days when the fees can't be read by plain code.

One question to one Claude model. The answer only goes into the GitHub issue
for a person to compare. Nothing here changes fees.json.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys

PROMPT = """
This is USCIS Form G-1055, the fee schedule. Give these paper filing fees:

- pp_fee: I-907 premium processing for a Form I-129 in the H-2B or R row only.
- h2a and h2b: the Form I-129 fees for H-2A petitions and H-2B petitions.
  named or unnamed: the row for named or unnamed workers.
  large: a regular petitioner. small: a small employer.
  filing: the filing fee. asylum: the Asylum Program Fee.
  fraud: the Fraud Prevention and Detection Fee.
- edition: the MM/DD/YY date at the foot of each page.

Write each amount as printed, like $1,234. If you can't find one, write "not found".
""".strip()


def connect():
    # Installed only when it's needed, so ordinary days stay quick and free.
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "anthropic>=2.25,<3"], check=True, timeout=180)
    import anthropic

    return anthropic.Anthropic(timeout=300)


def newest_model(client):
    """The newest model that can read a PDF, from the Opus line if there is one."""
    able = [
        m for m in client.models.list(lifecycle=["active"])
        if m.capabilities and m.capabilities.pdf_input.supported and m.capabilities.structured_outputs.supported
    ]
    return max(able, key=lambda m: (m.line == "opus", m.created_at)).id


def ask(client, pdf, names):
    model = newest_model(client)
    with client.messages.stream(
        model=model,
        max_tokens=16000,
        messages=[{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.standard_b64encode(pdf).decode()}},
            {"type": "text", "text": PROMPT},
        ]}],
        output_config={"format": {"type": "json_schema", "schema": {
            "type": "object",
            "properties": {name: {"type": "string"} for name in names},
            "required": list(names),
            "additionalProperties": False,
        }}},
    ) as stream:
        reply = stream.get_final_message()
    if reply.stop_reason != "end_turn":
        raise RuntimeError(reply.stop_reason)
    said = json.loads(next(b.text for b in reversed(reply.content) if b.type == "text"))
    # Only amounts and dates may reach the public issue.
    return model, {n: said[n] if re.fullmatch(r"[$\d,/]{1,12}", said[n]) else "not found" for n in names}


def suggest(pdf, names):
    """(model, {name: amount}), or (why there is none, {}). Never raises."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "because no AI key is set", {}
    try:
        return ask(connect(), pdf, names)
    except Exception as e:  # no model, no credit, no network: a person looks without it
        print(f"No AI suggestion: {type(e).__name__}")
        return f"because the AI couldn't be asked ({type(e).__name__})", {}
