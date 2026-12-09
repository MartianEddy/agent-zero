"""Show the approval status of Agent Zero's WhatsApp templates. Read-only.

    cd backend && PYTHONPATH=. .venv/bin/python ../scripts/check_whatsapp_templates.py

Needs two environment variables (read from backend/.env if present, never printed):
  WHATSAPP_ACCESS_TOKEN          the Cloud API token already used for sending
  WHATSAPP_BUSINESS_ACCOUNT_ID   the WhatsApp Business Account id (not the phone number id);
                                 in WhatsApp Manager, Settings, or the account switcher
Optional: --names a,b  to list other templates (default: the two result templates).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT = ("case_result_ready", "case_result_ready_swahili")
VERSION = os.environ.get("WHATSAPP_GRAPH_API_VERSION", "v25.0")


def load_env() -> None:
    path = Path(__file__).resolve().parents[1] / "backend" / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--names", default=",".join(DEFAULT))
    args = parser.parse_args()
    load_env()
    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
    waba = os.environ.get("WHATSAPP_BUSINESS_ACCOUNT_ID", "").strip()
    if not token or not waba:
        print("Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_BUSINESS_ACCOUNT_ID (see the docstring).")
        return 2
    exit_code = 0
    for name in [n.strip() for n in args.names.split(",") if n.strip()]:
        query = urllib.parse.urlencode(
            {"name": name, "fields": "name,status,category,language,rejected_reason,quality_score"}
        )
        request = urllib.request.Request(
            f"https://graph.facebook.com/{VERSION}/{waba}/message_templates?{query}",
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.load(response).get("data", [])
        except urllib.error.HTTPError as exc:
            print(f"{name}: HTTP {exc.code} (check the token's permission and the account id)")
            exit_code = 1
            continue
        if not data:
            print(f"{name}: not found in this account")
            exit_code = 1
        for item in data:
            quality = (item.get("quality_score") or {}).get("score", "-")
            reason = item.get("rejected_reason") or "-"
            print(
                f"{item.get('name'):30} {item.get('language'):6} {item.get('category'):15} "
                f"{item.get('status'):10} quality={quality} rejected_reason={reason}"
            )
            if item.get("status") != "APPROVED":
                exit_code = max(exit_code, 1)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
