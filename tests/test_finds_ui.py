"""The Finds step in a real browser (docs/FINDS.md): controls that hold still under a finger, the kind switch's place,
Play, chips, races and failed loads, tooltips. These are explorer.js wiring that the pure ExplorerCore tests
(tests/test_explorer.cjs) cannot reach.

Needs Playwright with Chromium, so it is skipped elsewhere (the project venv and CI do not have it):

    python3 -m pytest -q tests/test_finds_ui.py

It serves src/swath_observatory itself (explorer.html as the static build marks it) and blocks every other host.
"""
import json
import re
import threading
from collections import defaultdict
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

sync_api = pytest.importorskip('playwright.sync_api')

SRC = Path(__file__).resolve().parents[1] / 'src/swath_observatory'
ARGS = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader']
HEIGHTS = {390: 844, 768: 1024, 1440: 900, 2200: 1200}


class Handler(SimpleHTTPRequestHandler):
    page = None

    def translate_path(self, path):
        p = unquote(urlsplit(path).path)
        if p in ('/', '/explorer.html'): return str(self.page)
        for prefix in ('/static/', '/data/'):
            if p.startswith(prefix): return str(SRC / p[1:])
        return str(SRC / 'missing')

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store'); super().end_headers()

    def log_message(self, *args): pass


@pytest.fixture(scope='module')
def base(tmp_path_factory):
    page = tmp_path_factory.mktemp('finds-ui') / 'explorer.html'
    page.write_text((SRC / 'static/explorer.html').read_text().replace('<html lang="en">', '<html lang="en" data-delivery="static">'))
    server = ThreadingHTTPServer(('127.0.0.1', 0), type('H', (Handler,), {'page': page}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()


@pytest.fixture(scope='module')
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(args=ARGS)
        yield b
        b.close()


@pytest.fixture
def open_page(browser, base):
    contexts = []

    def make(w=1440, map_hook=False):
        ctx = browser.new_context(viewport={'width': w, 'height': HEIGHTS.get(w, 900)}, is_mobile=w < 500, has_touch=w < 500,
                                  reduced_motion='reduce')
        contexts.append(ctx)
        ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1[:/])'), lambda route: route.abort())
        pg = ctx.new_page(); pg.errors = []
        if map_hook:   # the Leaflet map, to pan it in a test
            pg.add_init_script("let _L;Object.defineProperty(window,'L',{configurable:true,get(){return _L},"
                               "set(v){_L=v;v.Map.addInitHook(function(){window.__findsMap=this;});}});")
        pg.on('pageerror', lambda e: pg.errors.append(str(e)))
        pg.on('console', lambda m: m.type == 'error' and 'net::ERR_FAILED' not in m.text and pg.errors.append(m.text))
        pg.goto(f'{base}/explorer.html'); pg.wait_for_function('window.SwathFinds')
        pg.evaluate('window.SwathFinds.ready')
        return pg
    yield make
    for ctx in contexts: ctx.close()


def finds(pg):
    """The globe's main button: straight to the Ships step at the featured place."""
    pg.click('#demo-globe'); wait_place(pg, 'panama')


def wait_place(pg, site, heading=None):
    js = (f"document.querySelector('#ship-sites .site[aria-pressed=\"true\"]')?.dataset.site==={json.dumps(site)}"
          "&&document.querySelector('#ship-night').textContent.length>0&&document.querySelector('#ship-list').children.length>0")
    if heading: js += f"&&document.querySelector('#step-3 h2').textContent==={json.dumps(heading)}"
    pg.wait_for_function(js, timeout=20000); pg.wait_for_timeout(150)


def pick(pg, site, heading=None):
    pg.evaluate('id=>document.querySelector(`#ship-sites .site[data-site="${id}"]`).click()', site); wait_place(pg, site, heading)


def kind(pg, kind_id, site, heading):
    pg.click(f'#find-kinds button[data-kind="{kind_id}"]'); wait_place(pg, site, heading)


def top(pg, sel):
    return round(pg.eval_on_selector(sel, 'e=>e.getBoundingClientRect().top'), 1)


def centre(pg, sel):
    return pg.eval_on_selector(sel, 'e=>{const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}')


def tap(pg, x, y):
    (pg.touchscreen.tap if pg.viewport_size['width'] < 500 else pg.mouse.click)(x, y); pg.wait_for_timeout(120)


def hit(pg, x, y):
    return pg.evaluate("([x,y])=>{const b=document.elementFromPoint(x,y)?.closest('button');return b?(b.id||b.textContent):null}", [x, y])


# One count everywhere: date line = the bar on screen = map badge = list (rows + "N more") = pressed chip. Under a pressed
# chip the date line and the badge name it and give the image's count without it ("No AIS match: 1 of 26 vessels").
CHECK = r'''()=>{
 const q=s=>document.querySelector(s), a=s=>[...document.querySelectorAll(s)], num=(s,re)=>{const m=(s||'').match(re);return m?Number(m[1]):null;};
 const night=num(q('#ship-night').textContent,/UTC · (?:[^·:]+: )?(\d+) /), on=a('#ship-chart .bar.on');
 const list=a('#ship-list .ship-row').length+(num(a('#ship-list > p.hint').map(p=>p.textContent).join(' '),/^(\d+) more/)||0);
 const pressed=a('#find-filters button[aria-pressed=true]').map(b=>num(b.textContent,/(\d+)$/));
 const names=a('#find-filters button[aria-pressed=true]').map(b=>b.textContent.replace(/ \d+$/,'')).join(' + ');
 const text=q('#ship-night').textContent, badge=q('#map-badge-text').textContent, isNamed=Boolean(names)&&text.includes(`UTC · ${names}: `);
 return {night,bar:on.length===1?Number(on[0].querySelector('.count').textContent):null,list,pressed,
   badge:num(badge,isNamed?/· [^·]+: (\d+) of \d+$/:/· (\d+) [^·]+$/),
   // a chip is named wherever a count is filtered by it; the plain form only when the image has nothing at the slider
   named:names?(isNamed?badge.includes(`· ${names}: `):night===0):!/: \d+ of /.test(text+badge)};}'''


def one_count(pg):
    c = pg.evaluate(CHECK)
    assert c['bar'] in (None, c['night']) and c['badge'] == c['night'] == c['list'] and c['named'], c
    assert all(n == c['night'] for n in c['pressed']), c


@pytest.mark.parametrize('w', [390, 768, 1440, 2200])
def test_controls_hold_still_under_a_finger(open_page, w):
    """docs/FINDS.md step 2: stepping images, moving the slider or pressing a chip never moves the chart, ‹ ›, the chips or
    the slider, even with the page scrolled to its end, where a shorter list used to clamp the scroll."""
    pg = open_page(w); finds(pg)
    # Singapore: size chips whose counts gain a digit at low scores; Rotterdam and Los Angeles: lists that lose their hint
    for site in ('tenerife', 'oban', 'singapore', 'rotterdam', 'losangeles'):
        pick(pg, site)
        if site != 'singapore':
            pg.evaluate("()=>{for(let i=0;i<60;i++)document.querySelector('#ship-prev').click()}")
            pg.evaluate('()=>scrollTo(0,document.documentElement.scrollHeight)'); pg.wait_for_timeout(150)
            x, y = centre(pg, '#ship-next'); y0 = top(pg, '#ship-next')
            for i in range(10):
                assert hit(pg, x, y) == 'ship-next', (site, i)
                tap(pg, x, y); one_count(pg)
                assert top(pg, '#ship-next') == y0, (site, 'tap', i + 1)
        summary = pg.text_content('#summary-3')
        s = pg.eval_on_selector('#ship-score', 'e=>[+e.min,+e.max,+e.step]')
        pg.evaluate("()=>{const e=document.querySelector('#ship-score');scrollTo(0,e.getBoundingClientRect().top+scrollY-350)}")
        ys = set()
        for v in range(s[0], s[1] + 1, s[2]):
            pg.evaluate("v=>{const e=document.querySelector('#ship-score');e.value=String(v);e.dispatchEvent(new Event('input'))}", v)
            ys.add((top(pg, '#ship-score'), top(pg, '#ship-next'))); one_count(pg)
            assert pg.text_content('#summary-3') == summary, 'the step summary holds still'
        assert len(ys) == 1, (site, ys)
        pg.evaluate("v=>{const e=document.querySelector('#ship-score');e.value=String(v);e.dispatchEvent(new Event('input'))}", 60)
    # every place with chips; at the page end when the chips are in view there, where a shorter page would clamp the scroll
    for site in ('losangeles', 'oban', 'raslaffan', 'malacca', 'sandiego', 'hongkong', 'bosphorus', 'goldengate', 'oresund'):
        pick(pg, site)
        pg.evaluate("()=>{const f=document.querySelector('#find-filters'), y=f.getBoundingClientRect().top+scrollY;"
                    "scrollTo(0,Math.min(y-420,document.documentElement.scrollHeight-innerHeight));"
                    "if(f.getBoundingClientRect().bottom>innerHeight||f.getBoundingClientRect().top<120)scrollTo(0,y-420)}")
        pg.wait_for_timeout(100); summary = pg.text_content('#summary-3')
        for i in range(len(pg.query_selector_all('#find-filters button'))):
            chip = f'#find-filters button:nth-child({i + 1})'
            if pg.eval_on_selector(chip, 'b=>b.disabled'): continue
            x, y = centre(pg, chip); y0, n0 = top(pg, chip), top(pg, '#ship-next'); label = pg.text_content(chip).rsplit(' ', 1)[0]
            tap(pg, x, y); one_count(pg)
            assert (top(pg, chip), top(pg, '#ship-next')) == (y0, n0), (site, label)
            assert (hit(pg, x, y) or '').startswith(label), (site, label, 'a second tap lands on the same chip')
            tap(pg, x, y)
            assert pg.text_content('#summary-3') == summary, 'the step summary holds still'
    assert pg.evaluate('document.documentElement.scrollWidth-innerWidth') <= 0
    assert not pg.errors, pg.errors


def test_kind_switch_and_the_globe_button_return_to_each_kinds_place(open_page):
    pg = open_page(1440); finds(pg)
    # Panama, shown by the globe's button (not picked), comes back after a trip to Slicks.
    kind(pg, 'slicks', 'tenerife', 'Possible slicks'); kind(pg, 'ships', 'panama', 'Ship-like objects')
    # Oban, picked: Slicks has no Oban, so Tenerife; Ships returns to Oban.
    pick(pg, 'oban'); kind(pg, 'slicks', 'tenerife', 'Possible slicks'); kind(pg, 'ships', 'oban', 'Ship-like objects')
    # The globe's red Ships button after Slicks returns to Oban too.
    kind(pg, 'slicks', 'tenerife', 'Possible slicks')
    pg.click('.steps button[data-step="1"]'); pg.click('#view-toggle'); pg.click('#demo-globe'); wait_place(pg, 'oban', 'Ship-like objects')
    # Tenerife picked in Ships carries over to Slicks.
    pick(pg, 'tenerife'); kind(pg, 'slicks', 'tenerife', 'Possible slicks')
    assert not pg.evaluate("document.querySelector('#ship-sites').offsetParent"), 'one place: no picker'
    assert not pg.errors, pg.errors


def test_play_shows_each_day_bars_busiest_image_and_bars_show_the_image_on_screen(open_page):
    pg = open_page(1440); finds(pg); pick(pg, 'oban')
    ds = json.loads((SRC / 'data/ships/oban-ships.json').read_text())
    counts = [sum(d['score'] >= ds['default_score'] for d in p['detections']) for p in ds['passes']]
    days = defaultdict(list)
    for n, p in enumerate(ds['passes']): days[p['datetime'][:10]].append(n)
    first = next(iter(days.values())); busiest = max(first, key=lambda n: (counts[n], -n))
    pg.click('#ship-play'); pg.click('#ship-play')
    assert pg.text_content('#map-badge-text').startswith(f'Image {busiest + 1} of 45'), pg.text_content('#map-badge-text')
    assert pg.text_content('#ship-play') == '▶ Play'
    pg.evaluate("()=>{for(let i=0;i<60;i++)document.querySelector('#ship-prev').click()}")
    for n in range(45):
        assert pg.text_content('#map-badge-text').startswith(f'Image {n + 1} of 45')
        one_count(pg)   # the bar holding the image on screen counts that image, not its day's busiest
        pg.click('#ship-next')
    assert not pg.errors, pg.errors


def test_a_pressed_chip_is_dropped_at_a_place_without_it(open_page):
    pg = open_page(1440); finds(pg); pick(pg, 'oban')
    pg.click('#find-filters button'); assert pg.get_attribute('#find-filters button', 'aria-pressed') == 'true'
    pick(pg, 'panama'); pick(pg, 'oban')
    assert pg.get_attribute('#find-filters button', 'aria-pressed') == 'false'
    one_count(pg)


def held(pg, pattern):
    """Requests matching pattern are held until released: [route, ...]."""
    routes = []; pg.route(pattern, lambda route: routes.append(route)); return routes


def wait_for(pg, cond, ms=10000):
    for _ in range(ms // 50):
        if cond(): return
        pg.wait_for_timeout(50)
    raise AssertionError('timed out')


def test_a_kind_switch_blanks_the_panel_until_the_new_place_loads(open_page):
    pg = open_page(1440); finds(pg)
    routes = held(pg, '**/data/finds/slicks/tenerife.json')
    pg.click('#find-kinds button[data-kind="slicks"]'); wait_for(pg, lambda: routes)
    assert pg.evaluate("['ship-night','ship-intro','summary-3'].map(id=>document.getElementById(id).textContent)") == ['', '', '']
    assert pg.evaluate("document.querySelector('#ship-list').children.length+document.querySelector('#ship-chart').children.length") == 0
    assert pg.is_hidden('#map-badge')
    pg.click('#ship-next'); pg.click('#ship-prev')   # nothing to step through, and no error
    routes[0].continue_(); pg.unroute('**/data/finds/slicks/tenerife.json')
    wait_place(pg, 'tenerife', 'Possible slicks'); one_count(pg)
    # one place, no picker: the summary names it, and only it (the chart gives the counts and the busiest night)
    assert pg.text_content('#summary-3') == 'Los Cristianos, Tenerife'
    assert not pg.errors, pg.errors


def test_a_place_that_loads_after_leaving_the_step_draws_nothing_until_it_is_opened(open_page):
    pg = open_page(1440); finds(pg)
    routes = held(pg, '**/data/ships/oban-ships.json')
    pg.evaluate("()=>document.querySelector('#ship-sites .site[data-site=\"oban\"]').click()"); wait_for(pg, lambda: routes)
    pg.click('.steps button[data-step="1"]')
    routes[0].continue_(); pg.unroute('**/data/ships/oban-ships.json')
    pg.wait_for_function("document.querySelector('#map-badge-text').textContent.includes('of 45')")
    pg.wait_for_timeout(300)
    assert pg.evaluate("document.querySelectorAll('img.ship-radar').length") == 0 and pg.is_hidden('#map-badge')
    pg.click('.steps button[data-step="3"]'); pg.wait_for_timeout(300)
    assert pg.evaluate("document.querySelectorAll('img.ship-radar').length") == 1 and pg.is_visible('#map-badge')


def test_failed_loads_leave_the_shown_place_and_are_fetched_again(open_page):
    pg = open_page(1440); finds(pg)
    # A sidecar that fails is not cached: the next visit fetches it again.
    asked = []; pg.on('request', lambda r: '/data/finds/ships/shape/goldengate.json' in r.url and asked.append(r.url))
    pg.route('**/data/finds/ships/shape/goldengate.json', lambda route: route.fulfill(status=500, body='no'))
    pick(pg, 'goldengate'); pg.unroute('**/data/finds/ships/shape/goldengate.json')
    pick(pg, 'panama'); pick(pg, 'goldengate')
    assert len(asked) == 2, asked
    # A place file that fails: the place on screen stays pressed and summarised, and Slicks → Ships returns to it.
    pick(pg, 'panama'); summary = pg.text_content('#summary-3')
    pg.route('**/data/ships/singapore-ships.json', lambda route: route.fulfill(status=500, body='no'))
    for _ in range(2):
        pg.evaluate("()=>document.querySelector('#ship-sites .site[data-site=\"singapore\"]').click()")
        pg.wait_for_function("document.querySelector('#status').textContent.includes('could not be loaded')")
        assert pg.get_attribute('#ship-sites .site[aria-pressed="true"]', 'data-site') == 'panama'
        assert pg.text_content('#summary-3') == summary
        if _: break
        kind(pg, 'slicks', 'tenerife', 'Possible slicks'); kind(pg, 'ships', 'panama', 'Ship-like objects')
    # The next place that loads clears the error line.
    pick(pg, 'rotterdam')
    assert 'could not be loaded' not in pg.text_content('#status') and 'error' not in pg.get_attribute('#status', 'class')



def test_finds_that_never_load_say_so_on_the_tab_after_any_action(browser, base):
    # Every kind's index fails: the Finds tab says so (it said "Loading…" forever), and the next action, which empties
    # the status line, does not take the message away.
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
    try:
        ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1[:/])'), lambda route: route.abort())
        for pattern in ('**/data/ships/sites.json', '**/data/finds/**'): ctx.route(pattern, lambda route: route.abort())
        pg = ctx.new_page(); pg.goto(f'{base}/explorer.html'); pg.wait_for_function('window.SwathFinds'); pg.evaluate('window.SwathFinds.ready')
        # The globe's "Ship finds →" opens that tab too; it used to load the Tenerife imagery example and empty the status.
        pg.click('#demo-globe'); pg.wait_for_timeout(300)
        assert pg.is_visible('#ships-locked') and pg.text_content('#ships-locked') == "Couldn't load. Reload the page."
        assert pg.text_content('#summary-2') == '' and pg.text_content('#providers') == ''
        assert pg.text_content('#status') == '', 'said once, on the tab; no status line repeats it'
        pg.click('.steps button[data-step="3"]')
        assert pg.text_content('#ships-locked') == "Couldn't load. Reload the page."
        pg.click('.steps button[data-step="1"]'); pg.click('#demo')
        pg.wait_for_function("document.querySelector('#summary-2').textContent.startsWith('6 radar')")
        assert pg.text_content('#status') == ''
        pg.click('.steps button[data-step="3"]')
        assert pg.is_visible('#ships-locked') and pg.text_content('#ships-locked') == "Couldn't load. Reload the page."
    finally:
        ctx.close()

def test_ship_finds_pressed_before_the_finds_load_waits_on_the_finds_tab(browser, base):
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
    try:
        held = []
        ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1[:/])'), lambda route: route.abort())
        ctx.route('**/data/ships/sites.json', lambda route: held.append(route))
        pg = ctx.new_page(); pg.goto(f'{base}/explorer.html'); pg.wait_for_function('window.SwathFinds')
        for _ in range(100):
            if held: break
            pg.wait_for_timeout(50)
        pg.click('#demo-globe'); pg.wait_for_timeout(300)
        assert pg.is_visible('#ships-locked') and pg.text_content('#ships-locked') == 'Loading…'
        assert pg.text_content('#summary-2') == ''
        held[0].continue_()
        wait_place(pg, 'panama')
    finally:
        ctx.close()


# Hover every mark in view, then pan the longest tooltip's mark 14 px from each edge of the map and hover it again.
TIPS = r'''async (pan)=>{
  const m=document.querySelector('#map').getBoundingClientRect(), bad=[], tick=()=>new Promise(res=>setTimeout(res,0));
  const marks=()=>[...document.querySelectorAll('.leaflet-overlay-pane path.leaflet-interactive')].filter(p=>p.classList.contains('ship-ping')||!p.classList.contains('site-dot')&&p.getAttribute('fill')!=='none')
    .filter(p=>{const r=p.getBoundingClientRect();return r.right>m.left&&r.left<m.right&&r.bottom>m.top&&r.top<m.bottom;});
  let edge='';
  const hover=async p=>{const r=p.getBoundingClientRect(), r0=r;p.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:r.left+r.width/2,clientY:r.top+r.height/2}));
    await tick();const t=[...document.querySelectorAll('.leaflet-tooltip-pane .leaflet-tooltip')].pop(), b=t&&t.getBoundingClientRect();
    p.dispatchEvent(new MouseEvent('mouseout',{bubbles:true}));
    if(b&&(b.left<m.left-1||b.right>m.right+1||b.top<m.top-1||b.bottom>m.bottom+1))bad.push([t.textContent,edge,Math.round(b.top-m.top),Math.round(m.bottom-b.bottom),Math.round(b.left-m.left),Math.round(m.right-b.right),Math.round(r0.left-m.left)]);
    return t?t.textContent.length:0;};
  const all=marks();let longest=null,len=-1;for(const p of all){const n=await hover(p);if(n>len){len=n;longest=p;}}
  if(pan&&longest)for(edge of ['top','bottom','left','right']){
    const r=longest.getBoundingClientRect(), x=r.left+r.width/2, y=r.top+r.height/2;
    const to={top:[x,m.top+14],bottom:[x,m.bottom-14],left:[m.left+14,y],right:[m.right-14,y]}[edge];
    window.__findsMap.panBy([x-to[0],y-to[1]],{animate:false});await tick();await hover(longest);
    window.__findsMap.panBy([to[0]-x,to[1]-y],{animate:false});await tick();
  }
  return {n:all.length,bad};}'''


@pytest.mark.parametrize('site,kind_id', [('oban', 'ships'), ('goldengate', 'ships'), ('tenerife', 'slicks')])
def test_map_tooltips_stay_inside_the_map_on_a_phone(open_page, site, kind_id):
    """FINDS.md: tooltips never run off the map, on any side; near the top or bottom edge they are moved inside."""
    pg = open_page(390, map_hook=True); finds(pg)
    if kind_id == 'slicks': kind(pg, 'slicks', 'tenerife', 'Possible slicks')
    else: pick(pg, site)
    pg.eval_on_selector('#map', 'e=>e.scrollIntoView({block:"start"})')
    marks = 0; total = int((re.search(r'of (\d+)', pg.text_content('#map-badge-text')) or [0, 1])[1])
    for n in range(total):
        out = pg.evaluate(TIPS, n < 3)
        marks += out['n']; assert not out['bad'], (n, out['bad'])
        pg.evaluate("()=>document.querySelector('#ship-next').click()"); pg.wait_for_timeout(50)
    assert marks > 0


def test_the_tenerife_example_continues_to_the_kind_on_screen(open_page):
    pg = open_page(1440); finds(pg); kind(pg, 'slicks', 'tenerife', 'Possible slicks')
    pg.click('.steps button[data-step="1"]'); pg.click('#demo')
    pg.wait_for_function("document.querySelector('#summary-2').textContent.startsWith('6 radar')")
    assert pg.text_content('#status') == '', 'no narration: the six rows and the Finds button say it'
    assert pg.text_content('#step-2 .next') == 'Finds →'
    pg.click('#step-2 .next'); wait_place(pg, 'tenerife', 'Possible slicks')
    assert not pg.errors, pg.errors


def test_a_place_that_loads_late_never_replaces_the_one_picked_after_it(open_page):
    """The stale-load guard: a place file that arrives after the user picked another place, or another kind, is dropped."""
    pg = open_page(1440); finds(pg)
    routes = held(pg, '**/data/ships/singapore-ships.json')
    pg.evaluate("()=>document.querySelector('#ship-sites .site[data-site=\"singapore\"]').click()"); wait_for(pg, lambda: routes)
    pick(pg, 'oban'); oban = pg.text_content('#summary-3')
    routes[0].continue_(); pg.unroute('**/data/ships/singapore-ships.json'); pg.wait_for_timeout(500)
    assert pg.get_attribute('#ship-sites .site[aria-pressed="true"]', 'data-site') == 'oban'
    assert pg.text_content('#summary-3') == oban and 'of 45' in pg.text_content('#map-badge-text'); one_count(pg)
    kind(pg, 'slicks', 'tenerife', 'Possible slicks'); kind(pg, 'ships', 'oban', 'Ship-like objects')
    # and while a kind switch loads its place (Singapore is cached now: Hong Kong)
    routes = held(pg, '**/data/ships/hongkong-ships.json')
    pg.evaluate("()=>document.querySelector('#ship-sites .site[data-site=\"hongkong\"]').click()"); wait_for(pg, lambda: routes)
    kind(pg, 'slicks', 'tenerife', 'Possible slicks')
    routes[0].continue_(); pg.unroute('**/data/ships/hongkong-ships.json'); pg.wait_for_timeout(500)
    assert pg.text_content('#step-3 h2') == 'Possible slicks' and pg.text_content('#summary-3').startswith('Los Cristianos, Tenerife')
    kind(pg, 'ships', 'oban', 'Ship-like objects')
    assert not pg.errors, pg.errors


def test_keyboard_focus_stays_on_a_chip_or_bar_after_it_redraws(open_page):
    pg = open_page(1440); finds(pg); pick(pg, 'goldengate')
    chip = '#find-filters button[data-filter="no-ais"]'
    pg.focus(chip); pg.keyboard.press('Space')
    assert pg.evaluate("document.activeElement.dataset.filter") == 'no-ais' and pg.get_attribute(chip, 'aria-pressed') == 'true'
    pg.keyboard.press('Space')
    assert pg.evaluate("document.activeElement.dataset.filter") == 'no-ais' and pg.get_attribute(chip, 'aria-pressed') == 'false'
    pick(pg, 'oban'); bar = '#ship-chart .bar:not(.on)'
    key = pg.get_attribute(bar, 'data-bar'); pg.focus(f'#ship-chart .bar[data-bar="{key}"]'); pg.keyboard.press('Enter')
    assert pg.evaluate("[document.activeElement.dataset.bar,document.activeElement.classList.contains('on')]") == [key, True]
    pg.keyboard.press('Tab'); assert pg.evaluate("document.activeElement.closest('#ship-chart')!==null||document.activeElement.id==='ship-prev'")
    assert not pg.errors, pg.errors


def test_a_pressed_chip_is_named_by_the_date_line_and_the_map_badge(open_page):
    pg = open_page(1440); finds(pg); pick(pg, 'oresund')
    m = re.search(r'UTC · (\d+) vessels?$', pg.text_content('#ship-night')); total = int(m[1])
    pg.click('#find-filters button[data-filter="no-ais"]'); one_count(pg)
    night, badge = pg.text_content('#ship-night'), pg.text_content('#map-badge-text')
    n = int(re.search(r'UTC · No AIS match: (\d+) of (\d+) vessels$', night)[1])
    assert f'No AIS match: {n} of {total} vessels' in night and badge.endswith(f'· No AIS match: {n} of {total}') and 'found' not in badge
    assert n < total


def test_the_ships_summary_and_rows_repeat_nothing_shown_elsewhere(open_page):
    pg = open_page(1440); finds(pg)
    # The pressed place button names the place and its images, the chart each image's count and the busiest one, and on a
    # one-image place the date line gives its count: the Ships summary would only repeat them.
    for site in ('panama', 'goldengate'):
        pick(pg, site); assert pg.text_content('#summary-3') == '', site
    # No rank number on screen (the map rings carry none); each Locate's name carries its place in the list, its row and
    # its badge, so rows that read alike (Panama: "99% · ~200 m" twice) still get distinct names.
    for site in ('panama', 'oresund', 'tenerife'):
        pick(pg, site)
        rows = pg.evaluate("[...document.querySelectorAll('#ship-list .ship-row')].map(r=>[r.querySelector('b'),r.querySelector('span').textContent,r.querySelector('.badge')?.textContent,r.querySelector('button').getAttribute('aria-label')])")
        n = len(rows)
        assert rows and all(b is None and label == f'Locate find {i + 1} of {n}: {text}' + (f', {badge}' if badge else '')
                            for i, (b, text, badge, label) in enumerate(rows)), (site, rows)
        assert len({label for *_, label in rows}) == n, (site, rows)
    assert not pg.errors, pg.errors


@pytest.mark.parametrize('w', [390, 1440])
def test_the_card_follows_the_list_and_the_blank_sits_at_the_end(open_page, w):
    """A short list leaves no blank between it and "How reliable is this?"; the page keeps its height below Continue."""
    pg = open_page(w); finds(pg); pick(pg, 'tenerife')
    height = pg.evaluate('document.documentElement.scrollHeight')
    for _ in range(19):
        if pg.text_content('#ship-night').startswith('Feb 19'): break
        pg.click('#ship-prev') if pg.text_content('#ship-night') > 'Feb 19' else pg.click('#ship-next')
    assert pg.text_content('#ship-night').startswith('Feb 19') and pg.text_content('#ship-list').startswith('No vessels')
    gap = pg.evaluate("document.querySelector('#model-card').getBoundingClientRect().top-document.querySelector('#ship-list').lastElementChild.getBoundingClientRect().bottom")
    assert gap <= 40, gap   # the line's and the card's margins; it was 335 px at 390
    assert pg.evaluate('document.documentElement.scrollHeight') >= height


def test_a_kind_with_one_place_that_fails_points_to_a_retry_that_exists(open_page):
    pg = open_page(1440); finds(pg)
    pg.route('**/data/finds/slicks/tenerife.json', lambda route: route.fulfill(status=500, body='no'))
    pg.click('#find-kinds button[data-kind="slicks"]')
    pg.wait_for_function("document.querySelector('#status').textContent.includes('could not be loaded')")
    assert pg.text_content('#status').endswith('Reload the page to try again.')
    assert pg.eval_on_selector('#ship-score', 'e=>e.disabled') and pg.text_content('#ship-score-value') == ''
    pg.unroute('**/data/finds/slicks/tenerife.json'); kind(pg, 'ships', 'panama', 'Ship-like objects')
    assert not pg.eval_on_selector('#ship-score', 'e=>e.disabled')


# A gold site dot at zoom 8, panned 14 px from each edge of the map and hovered: its name stays inside the map.
SITE_TIP = r'''async ()=>{
  const map=window.__findsMap, m=document.querySelector('#map').getBoundingClientRect(), tick=()=>new Promise(r=>setTimeout(r,0)), bad=[];
  map.setZoom(8,{animate:false});await tick();
  const mid=[m.left+m.width/2,m.top+m.height/2], dist=p=>{const r=p.getBoundingClientRect();return Math.hypot(r.left+r.width/2-mid[0],r.top+r.height/2-mid[1]);};
  const dot=[...document.querySelectorAll('path.site-dot')].sort((a,b)=>dist(a)-dist(b))[0];
  for(const edge of ['top','bottom','left','right']){
    const r=dot.getBoundingClientRect(), x=r.left+r.width/2, y=r.top+r.height/2;
    const to={top:[x,m.top+14],bottom:[x,m.bottom-14],left:[m.left+14,y],right:[m.right-14,y]}[edge];
    map.panBy([x-to[0],y-to[1]],{animate:false});await tick();
    const q=dot.getBoundingClientRect();dot.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:q.left+q.width/2,clientY:q.top+q.height/2}));await tick();
    const t=[...document.querySelectorAll('.leaflet-tooltip-pane .leaflet-tooltip')].pop(), b=t&&t.getBoundingClientRect();
    dot.dispatchEvent(new MouseEvent('mouseout',{bubbles:true}));
    if(!b)bad.push([edge,'no tooltip']);
    else if(b.left<m.left-1||b.right>m.right+1||b.top<m.top-1||b.bottom>m.bottom+1)bad.push([t.textContent,edge,Math.round(b.top-m.top),Math.round(m.bottom-b.bottom),Math.round(b.left-m.left),Math.round(m.right-b.right)]);
    map.panBy([to[0]-x,to[1]-y],{animate:false});await tick();
  }
  return bad;}'''


@pytest.mark.parametrize('w', [390, 1440])
def test_site_dot_tooltips_stay_inside_the_map(open_page, w):
    pg = open_page(w, map_hook=True); finds(pg); pick(pg, 'oban')   # the longest place name
    pg.eval_on_selector('#map', 'e=>e.scrollIntoView({block:"start"})')
    assert pg.evaluate(SITE_TIP) == []
