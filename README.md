# H-2A / H-2B USCIS Fee Calculator

A single-page web calculator for USCIS paper-filing fees on H-2A (agricultural) and H-2B (non-agricultural) visa petitions, with an automatic daily check of the live USCIS Form G-1055 that alerts on changes.

🔗 **Live calculator:** https://lthurgood.github.io/VisaFeeCalculator/

---

## What it does

Enter the visa type, named vs. unnamed beneficiaries, employer size, and (for H-2B) whether you want premium processing. The calculator computes:

- **I-129 filing fee**: varies by visa, beneficiary type, and employer size
- **Fraud Prevention & Detection Fee**: H-2B only, flat $150
- **I-907 Premium Processing Fee**: optional for H-2B, $1,780
- **Asylum Program Fee**: $0 / $300 / $600 by employer size
- **Multi-petition handling**: automatically splits >25 named workers into separate I-129 petitions per 8 C.F.R. § 214.2(h)(2)(ii)

Outputs a printable PDF audit report with reference ID, employer name, preparer name, and timestamp suitable for filing documentation.

---

## How the fee data stays current

The fees come from USCIS Form G-1055, which USCIS revises a few times a year. A GitHub Actions job checks them once a day. It's set for 16:10 UTC (8:10 AM Pacific in winter, 9:10 AM in summer), but that time is only approximate: GitHub often starts it several hours late. It takes a few seconds, costs nothing and uses no AI.

### The daily fee check

Each run reads the fees from two USCIS sources with plain code:

1. The text of the G-1055 PDF.
2. The fee tables on https://www.uscis.gov/g-1055.

It finds each amount by its label. If a label, an amount or the order isn't what it expects, it stops and says so instead of guessing. Both sources must show the same edition and the same amounts.

| What it finds | What happens |
|---|---|
| Same amounts | Updates the "last checked" time |
| New edition, same amounts | Saves the new edition date by itself |
| New amounts | Keeps the old ones, shows a warning on the calculator, and opens an issue for a person to confirm |
| New wording around the fees | Opens an issue that shows the old and new wording, even if no amount changed |
| USCIS can't be reached or read, or the two sources don't agree | Keeps the last good amounts, shows a warning, and opens an issue |

### Accepting new fees

When USCIS changes a fee, the issue shows the old and new amounts. Compare them with the G-1055, then:

1. Open **Actions**, then **Check USCIS G-1055 Fees**, then **Run workflow**.
2. Tick **Accept the new fees** and run it.
3. Close the issue.

The job reads USCIS again and saves the amounts. It refuses, and the run shows as failed, if the amounts aren't the ones in the issue or can't be read for certain.

### If USCIS changes its wording

New text can mean a new fee, or a new limit on workers in one petition, and the calculator wouldn't know about either. The issue shows the old and new wording. Update `index.html` if it changes what an employer pays.

If a label the check looks for is gone, it reports that it couldn't read the fees. Update the labels near the top of `scripts/read_fees.py` and run the tests.

On those days only, the job can ask a Claude model to read the PDF and put its answer in the issue as a suggestion. It never changes the fees. The job asks Anthropic which models exist and picks the newest suitable one, so no model name has to be kept up to date. This needs an `ANTHROPIC_API_KEY` secret with credit, and is one question for each new issue, probably under $1. Without a key, the job does everything else the same.

### Form editions and mailing addresses

The same run also reads which editions of the I-129, I-907, G-1450, G-1650, G-28 and I-140 USCIS accepts, and where H-2B petitions with premium processing are mailed, from the USCIS form pages. It saves them in `filing-rules.json` and opens an issue when one changes. If a page can't be read, its last good value stays and `status` says which page failed. If that page still can't be read the next day, an issue opens for it.

### Notifications

GitHub issues opened by the bot fan out automatically to:
- **Slack**, via the GitHub Slack app subscribed to repo issues (`/github subscribe lthurgood/VisaFeeCalculator issues`)
- **Email**, via standard GitHub notification settings
- **Mobile push**, via the GitHub mobile app

If a check breaks, or GitHub refuses to open an issue, the run shows as failed and GitHub emails about it. What was read is still saved.

Silent runs produce no noise. You only hear from it when there's a decision for a human to make.

---

## Calculator UI

The badge at the top of the calculator displays the current verification status:

> ✓ Fees verified · Ed. 05/06/26 · Checked May 8, 9:32 PM

Timestamps render in the visitor's local timezone. The badge turns amber and a warning banner appears if a change is detected, the automated check has failed, or the last check is more than 3 days old.

---

## Architecture

| File | Purpose |
|---|---|
| `index.html` | Single-page calculator + PDF report generator |
| `fees.json` | Fee data + status fields (consumed by the calculator) |
| `filing-rules.json` | Form editions and H-2B mailing addresses |
| `scripts/check_fees.py` | The daily fee check |
| `scripts/read_fees.py` | Reads the amounts from the PDF and the fee page |
| `scripts/ask_ai.py` | The AI suggestion, for days the fees can't be read |
| `scripts/check_forms.py` | The form edition and address check |
| `scripts/common.py` | Downloading and opening issues, used by both checks |
| `.github/workflows/check-fees.yml` | Runs both checks once a day and saves the results |
| `.fee_check_state.json` | New amounts waiting for a person to accept, and the wording around the fees |

The `fees.json` file is intentionally user-facing: the calculator fetches it on page load and renders both the fee values and the verification status from it. The `.fee_check_state.json` file is internal state for the verifier and isn't read by the calculator.

---

## Running the check locally

```bash
pip install requests pypdf==6.21.4
python scripts/check_fees.py
```

Without `GITHUB_TOKEN` and `GITHUB_REPOSITORY` set, it prints the issue it would open instead of opening it. It does update `fees.json`.

The tests need no network and no key:

```bash
python scripts/test_check_fees.py
python scripts/test_check_forms.py
```

---

## Disclaimer

This calculator is informational. Always verify current fees directly against the live USCIS Form G-1055 at https://www.uscis.gov/g-1055 before submitting any petition. This tool does not constitute legal advice. Consult a licensed immigration attorney for guidance specific to your situation.

---

## License

MIT. © 2026 Inukshuk, LLC.
