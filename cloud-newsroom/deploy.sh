#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
python3 - <<'PY'
from pathlib import Path
from shutil import copy2, copytree, rmtree

here = Path.cwd()
public = here.parent / 'newsroom-public'
if not public.is_dir():
    public = here.parent
assets = here / '.assets'
if assets.exists():
    rmtree(assets)
assets.mkdir()
for name in ('index.html', 'archive.html', 'latest.json', 'manifest.json',
             'assets', 'articles', 'icons'):
    source = public / name
    if source.is_dir():
        copytree(source, assets/name)
    elif source.is_file():
        copy2(source, assets/name)
copytree(here.parent/'source-watch/cardnews/admin', assets/'admin')
PY
wrangler deploy --name moondo-20261214-room-18 "$@"
