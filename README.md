# Swath

[Live explorer](https://swath-observatory.vercel.app/explorer.html) · [Imagery and data sources](docs/OBSERVATORY.md) · [Radar analysis](docs/EVIDENCE.md)

Swath is an independent satellite imagery explorer. Compare radar observations of Tenerife, trace changes in Himalayan glaciers, or inspect ship-like radar returns alongside historical vessel reports. It uses public imagery from ICEYE and Copernicus Sentinel-2.

## Try it locally

Python 3.11 or newer can build the static edition without installing packages.

```sh
python3 scripts/build_pages.py
python3 -m http.server 8790 --bind 127.0.0.1 --directory dist
```

Open [Explore](http://127.0.0.1:8790/explorer.html) and pick **Tenerife example**. Move between acquisitions, compare a pair, then open **Finds** to inspect the observations behind each marker. The bundled data works without an account. The globe texture, Three.js and online map tiles require a network connection. This edition uses Leaflet with OpenStreetMap.

| Workspace | What to explore |
| --- | --- |
| [Explore](docs/EXPLORER.md) | Choose a study area, inspect dated imagery and save an investigation with source links. |
| [Archive](docs/OBSERVATORY.md) | Compare nine Sentinel-2 mosaics across Siachen, eastern Ladakh and the Karakoram with dated GLIMS glacier outlines. |
| [Evidence](docs/EVIDENCE.md) | Review 19 radar acquisitions, compare three pairs, and export a record of the evidence and your notes. |

Static notes stay in your browser. Export a dossier to keep a copy.

## Live imagery search

The local Python service adds public imagery searches and bounded optical previews. Run it in place of the static server.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,observatory]'
bash scripts/observatory.sh
```

Reopen [Explore](http://127.0.0.1:8790/explorer.html). The local Archive stores its notebook in `.observatory-data/`.

To try the separate fleet simulator, run `bash scripts/dev.sh` in the same environment and open [the console](http://127.0.0.1:8787/). The script generates a temporary secret for the two local processes. Orders, prices, deliveries and notifications are simulated.

## How to read the results

The [ship detector](docs/SHIPS.md) runs offline. Swath ships the computed results and previews. Model weights and raw vessel reports are excluded. A radar return alone does not establish vessel identity. A missing [AIS match](docs/FINDS-AIS.md) can reflect gaps in coverage. A [possible slick](docs/FINDS-SLICKS.md) can also be a look-alike.

See the [Finds architecture](docs/FINDS.md), [size and heading estimates](docs/FINDS-SHAPE.md) and [timeline](docs/FINDS-TIMELINE.md) for methods and limitations.

## Check the build

With the Python environment above and Node.js 22 or newer, run the following from the repository root.

```sh
python scripts/build_pages.py
node --test tests/*.cjs
python -m pytest -q
```

Some tests need optional OpenCV or Playwright with Chromium. Checks that reproduce individual calculations from the original source caches skip when those files are absent.

## Sources and attribution

Swath is independent of ICEYE. Contains modified ICEYE SAR Open Data, © ICEYE, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Contains modified Copernicus Sentinel data. Acquisition dates, terms and processing details accompany the datasets and appear in the [evidence notes](docs/EVIDENCE.md) and [archive documentation](docs/OBSERVATORY.md).

The map uses [Leaflet](src/swath_observatory/static/vendor/LICENSE) and © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Globe rendering uses [Three.js](https://github.com/mrdoob/three.js) and the [three-globe](https://github.com/vasturiano/three-globe) night texture. See the [vessel data credits](docs/FINDS-AIS.md#data-sources-and-licences) and [slick analysis](docs/FINDS-SLICKS.md) for additional sources and terms.
