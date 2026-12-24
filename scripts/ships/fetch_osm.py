"""Fetch the OpenStreetMap coastline, piers and breakwaters around Los Cristianos (Overpass API)."""
import json, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QUERY = ('[out:json][timeout:60];(way["natural"="coastline"](28.0,-16.76,28.1,-16.65);'
         'way["man_made"~"pier|breakwater|groyne"](28.0,-16.76,28.1,-16.65););out geom;')

for endpoint in ('https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'):
    out = subprocess.run(['curl', '-s', '--max-time', '90', '-X', 'POST', endpoint, '--data-urlencode', f'data={QUERY}'], capture_output=True, text=True).stdout
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        continue
    (ROOT / 'work/ships/osm.json').write_text(json.dumps(data)); print(len(data['elements']), 'ways from', endpoint); break
else:
    raise SystemExit('No Overpass endpoint answered')
