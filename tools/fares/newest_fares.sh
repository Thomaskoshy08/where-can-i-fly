#!/usr/bin/env bash
# Puts the newest fares in data/fares.json: the ones on the branch fares-live
# (.github/workflows/fares.yml) if they were checked after the ones here.
# Without that branch, or if it can't be read, data/fares.json stays as it is.
set -euo pipefail
cd "$(dirname "$0")/../.."
live=$(mktemp)
trap 'rm -f "$live"' EXIT
if git fetch -q --depth 1 origin fares-live && git show FETCH_HEAD:fares.json > "$live"; then
  python3 - "$live" data/fares.json <<'PY'
import json
import shutil
import sys

live, here = sys.argv[1:]


def stamp(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data.get('updated', '') if data.get('fares') else ''
    except (OSError, ValueError):
        return ''


if stamp(live) > stamp(here):
    shutil.copyfile(live, here)
    print('Using the fares from fares-live,', stamp(here))
else:
    print('The fares here are the newest,', stamp(here))
PY
else
  echo 'No fares-live branch: using the fares here.'
fi
