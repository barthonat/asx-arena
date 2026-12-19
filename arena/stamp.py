"""Add a content hash to the dashboard's script and style links
(app.js?v=1a2b3c4d), so browsers never mix a new page with old cached files.
Run before every deploy: python -m arena.stamp"""
import hashlib
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
ASSETS = ["theme.js", "style.css", "vendor/chart.umd.js", "glossary.js", "app.js"]


def main():
    index = SITE / "index.html"
    html = index.read_text()
    for a in ASSETS:
        f = SITE / a
        if not f.exists():
            continue
        v = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
        html = re.sub(r'((?:src|href)=")' + re.escape(a) + r'(?:\?v=[0-9a-f]+)?(")', rf"\g<1>{a}?v={v}\g<2>", html)
    index.write_text(html)
    print("Stamped", ", ".join(ASSETS))


if __name__ == "__main__":
    main()
