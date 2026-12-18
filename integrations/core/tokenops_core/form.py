"""Send one reviewed payload to the maintainers' Google Form: the only upload TokenOps can make.

``FORM`` is the whole configuration: the form's address and the entry id of each of its five
questions. ``$TOKENOPS_DIAGNOSTICS_FORM`` replaces it with another Google Form, as the same JSON; ``{}``
means no form, so ``send`` only writes a local file. Nothing here runs unless the user runs ``send``.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

FORM = {
    "url": "https://docs.google.com/forms/d/e/"
    "1FAIpQLSdgieXMDSyKIjQ9QSIf3AkTrgPO8dDJHdwax4NEBGNYf_tCVA/formResponse",
    "schema_version": "entry.1534462364",
    "agent": "entry.1729541856",
    "plugin_version": "entry.704225427",
    "submission_id": "entry.793997126",
    "payload": "entry.607944215",
}
FIELDS = ("schema_version", "agent", "plugin_version", "submission_id", "payload")
URL = re.compile(r"https://docs\.google\.com/forms/d/e/[A-Za-z0-9_-]+/formResponse")
ENTRY = re.compile(r"entry\.[0-9]+")


def do_not_track() -> bool:
    """https://consoledonottrack.com: set to anything but 0 or false."""
    return os.environ.get("DO_NOT_TRACK", "").strip().lower() not in ("", "0", "false")


def config() -> dict[str, str] | None:
    """The form to send to, or None when there is none or it is not a Google Form."""
    given = os.environ.get("TOKENOPS_DIAGNOSTICS_FORM")
    try:
        form = json.loads(given) if given else FORM
    except ValueError:
        return None
    if not isinstance(form, dict) or not URL.fullmatch(str(form.get("url", ""))):
        return None
    return form if all(ENTRY.fullmatch(str(form.get(f, ""))) for f in FIELDS) else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return None  # a form that wants a sign-in redirects: a failure, not a submission


def post(form: dict[str, str], text: str) -> str:
    """Submit ``text``, the payload as the user saw it: '' when the form took it, else why not."""
    data = json.loads(text)
    answers = {form[f]: str(data[f]) for f in FIELDS if f != "payload"}
    answers[form["payload"]] = text
    body = urllib.parse.urlencode(answers).encode()
    request = urllib.request.Request(form["url"], data=body, headers={"User-Agent": "tokenops"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=20) as r:
            return "" if r.status == 200 else f"the form answered HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"the form answered HTTP {e.code}"
    except OSError as e:
        return f"could not reach the form ({type(e).__name__})"
