import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / 'src/swath_observatory/static/explorer.html').read_text()
MODEL = json.loads((ROOT / 'src/swath_observatory/data/ships/panama-ships.json').read_text())['model']
FACTS = dict(re.findall(r'data-fact="([\w-]+)">([^<]+)<', HTML))


def test_bubble_numbers_match_the_published_model_card():
    # Retraining changes these; the bubble must be updated with the model card, never left stale.
    iceye = MODEL['held_out']['mrssd-iceye-scene-test']
    assert FACTS['iceye-recall'] == f"{round(iceye['recall'] * 100)}%"


def test_bubble_training_counts_are_pinned_and_name_only_training_data():
    # Pinned from scripts/ships/datasets.py training_sets()['train'] (needs the ML env, so not recomputed here):
    # 9,861 MRSSD + SSDD train chips with 24,299 boxes. HRSID is test-only and must not be named as training data.
    bubble = HTML.split('id="model-bubble"')[1].split('</details>')[0]
    assert FACTS['train-chips'] == '9,861' and FACTS['train-ships'] == '24,299'
    assert 'MRSSD and SSDD' in bubble and 'HRSID' not in bubble


def test_bubble_recall_is_tied_to_the_test_set():
    # The 88% is a benchmark on held-out test images, not the rate for the place on screen (Tenerife hand check is lower).
    step = HTML.split('data-fact="iceye-recall"')[1].split('</li>')[0]
    assert 'held-out ICEYE test images' in step
