"""Use the already-installed system Chromium for Playwright's default launch."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import re

with sync_playwright() as p:
    executable=Path(p.chromium.executable_path)
match=re.fullmatch(r'chromium-(\d+)',executable.parents[1].name)
if not match:raise RuntimeError('Unexpected Playwright Chromium layout: '+str(executable))
headless=executable.parents[2]/('chromium_headless_shell-'+match.group(1))/'chrome-linux/headless_shell'
for path in (executable,headless):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():path.symlink_to('/usr/bin/chromium')
print('System Chromium aliases configured')
