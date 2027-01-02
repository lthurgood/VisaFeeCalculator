"""What the fee check and the filing rules check share."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import requests

GH_API = "https://api.github.com"
HTTP_TIMEOUT = 30


def now_utc_str():
    """Human-readable UTC for issue bodies."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def now_utc_iso():
    """ISO-8601 UTC timestamp for last_checked field. The calculator parses this client-side."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def download(url):
    for attempt in range(3):
        try:
            r = requests.get(
                url, timeout=HTTP_TIMEOUT,
                headers={"User-Agent": "VisaFeeCalculator-FeeChecker/3.0"},
            )
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def open_issue(title, body):
    """Opens an issue unless one with this title is open. body can be a function, called only if it's needed.

    Raises when GitHub refuses, so that the run shows as failed.
    """
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        print(f"GITHUB_TOKEN/REPOSITORY not set, printing instead.\nTITLE: {title}\n{body() if callable(body) else body}")
        return
    existing = requests.get(
        f"{GH_API}/repos/{repo}/issues",
        params={"state": "open", "per_page": 50},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=HTTP_TIMEOUT,
    )
    existing.raise_for_status()
    for issue in existing.json():
        if issue["title"] == title:
            print(f"Issue already open: {issue['html_url']} - skipping duplicate.")
            return
    r = requests.post(
        f"{GH_API}/repos/{repo}/issues",
        json={"title": title, "body": body() if callable(body) else body, "labels": ["fee-check"]},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=HTTP_TIMEOUT,
    )
    if r.status_code != 201:
        raise RuntimeError(f"GitHub didn't open the issue '{title}': {r.status_code} {r.text[:300]}")
    print(f"Issue created: {r.json().get('html_url')}")
