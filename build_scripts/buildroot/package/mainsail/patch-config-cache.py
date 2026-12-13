#!/usr/bin/env python3
"""Adjust the pinned Mainsail release to read the active printer mode on each load."""
import hashlib
from pathlib import Path
import re
import sys


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one Mainsail build marker: {old}")
    return text.replace(old, new)


def patch(root):
    index = root / "index.html"
    worker = root / "sw.js"
    html = index.read_text()
    # Keep relative imports and Vite's absolute preload URLs in one module graph.
    asset_dir = "assets-ad5m-v1"
    entry_name, = re.findall(r'<script type="module" crossorigin src="/assets/([^"/]+\.js)"', html)
    entry = root / "assets" / entry_name
    bundle = replace_once(entry.read_text(), 'fetch("".concat("/","config.json"))',
                          'fetch("/config.json",{cache:"no-store"})')
    html = html.replace('"/assets/', f'"/{asset_dir}/')
    sw = worker.read_text()
    # Let the request's no-store policy reach the network on service-worker clients too.
    sw = replace_once(sw, ',s.registerRoute((s=>s.url.pathname.startsWith("/config.json")),'
                          'new s.StaleWhileRevalidate({cacheName:"config.json",plugins:[]}),"GET")', '')
    sw = replace_once(sw, 'denylist:[', r'denylist:[/^\/config\.json$/,')
    sw = sw.replace('"assets/', f'"{asset_dir}/')
    old_revision, = re.findall(r'url:"index\.html",revision:"([a-f0-9]+)"', sw)
    sw = replace_once(sw, old_revision, hashlib.sha256(html.encode()).hexdigest())

    for script in entry.parent.glob("*.js"):
        source = bundle if script == entry else script.read_text()
        if script == entry or '"assets/' in source:
            script.write_text(source.replace('"assets/', f'"{asset_dir}/'))
    alias = root / asset_dir
    if not alias.is_symlink() or alias.readlink() != Path("assets"):
        alias.symlink_to("assets", target_is_directory=True)
    worker.write_text(sw)
    index.write_text(html)


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
