#!/usr/bin/env python3
"""Point the website and the app's help links at a new address.

Usage: python scripts/set-site-url.py https://example.com
A custom domain also gets a CNAME file; a github.io address removes it.
"""
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'website'
LINKED = (ROOT / 'voice_assistant/ui/help_links.py', ROOT / 'docs/install.md')


def main() -> None:
    if len(sys.argv) != 2 or not re.fullmatch(r'https://[\w.-]+(/[\w./-]*)?', sys.argv[1]):
        raise SystemExit(__doc__)
    new = sys.argv[1].rstrip('/') + '/'
    match = re.search(r'<link rel="canonical" href="([^"]+)"', (SITE / 'index.html').read_text(encoding='utf-8'))
    if not match:
        raise SystemExit('No canonical link found in website/index.html')
    old = match.group(1)
    for path in (*sorted(SITE.rglob('*')), *LINKED):
        if path in LINKED or path.suffix in {'.html', '.xml', '.txt'}:
            text = path.read_text(encoding='utf-8')
            if old in text:
                path.write_text(text.replace(old, new), encoding='utf-8')
                print(f'updated {path.relative_to(ROOT)}')
    host, cname = urlsplit(new).hostname, SITE / 'CNAME'
    if host.endswith('.github.io'):
        cname.unlink(missing_ok=True)
    else:
        cname.write_text(host + '\n', encoding='utf-8')
    print(f'{old} -> {new}')


if __name__ == '__main__':
    main()
