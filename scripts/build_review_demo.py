"""Print a self-contained synthetic demo. Run with PYTHONPATH=src."""
import itertools
import json
from pathlib import Path

from avera.web.explanation import choices
from avera.web.server import review_project

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/avera/web/static"
# Local Bonsai selections from 1ff20fb. Fail if the underlying evidence changes.
RECORDINGS = {
    "bms-fast-charge": "The check was blocked. AVERA reports confirmed regression (risk: high). In BMS-SIL-FASTCHARGE-01, max cell temp c went from 47.1 to 52.8, outside the limit for BMS-REQ-112 (<= 50.0). Suggested next check: BMS-HIL-FASTCHARGE-07.",
    "bms-insufficient-evidence": "The check requires review. AVERA reports insufficient evidence (risk: unknown). BMS-REQ-112 has no current measurement to verify its limit. Suggested next check: BMS-HIL-FASTCHARGE-07.",
    "bms-successful-change": "The check passed. AVERA reports successful change (risk: low). In BMS-SIL-FASTCHARGE-01, max cell temp c went from 48.6 to 46.2, within the limit for BMS-REQ-112 (<= 50.0). Suggested next check: BMS-HIL-FASTCHARGE-07."
}


def build():
    samples = {}
    for name, recording in RECORDINGS.items():
        review = review_project(name, ROOT / "fixtures" / name, "general")
        options = choices(review)
        if not any(" ".join(items) == recording for items in itertools.product(*options.values())):
            raise ValueError(f"Stale recording: {name}")
        samples[name] = dict(review=review, recording=recording)
    data = json.dumps(samples, allow_nan=False).replace("<", "\\u003c")
    if any(s in data for s in ("/Users/", "/Volumes/", "/private/", "/home/", "explanation_id")):
        raise ValueError("Unexpected local data")
    html = (STATIC / "index.html").read_text()
    html = html[:html.index("<dialog")] + html[html.index("</dialog>") + len("</dialog>"):]
    html = html.replace('<button type="button" class="primary" id="open-upload">Check your files</button>',
                        '<strong>Synthetic examples</strong>')
    css = (STATIC / "app.css").read_text()
    js = (STATIC / "app.js").read_text()
    html = html.replace('<link rel="stylesheet" href="/app.css">',
                        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">"""
                        + f"<style>{css}</style>")
    html = html.replace('<script src="/app.js" defer></script>', '')
    return html.replace("</body>", f"<script>window.samples={data};</script><script>{js}</script></body>")


if __name__ == "__main__":
    print(build())
