import json, math, threading, http.server, socketserver, sys, os, shutil
from playwright.sync_api import sync_playwright

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8780
ROOT = '/tmp'
CARD = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), '..', 'power-flow-card-plus.js')
if not os.path.exists(CARD):
    CARD = '/home/iuarchbtw/GIT_Personal/HASC/power-flow-invertor-cards/power-flow-card-plus.js'

shutil.copy(CARD, '/tmp/power-flow-card-plus.js')

HTML = r"""<!doctype html><html><head><meta charset='utf-8'>
<style>body{margin:0;background:#111;padding:20px;font-family:sans-serif;}#c{width:500px;}</style></head>
<body><div id="c"></div>
<script type="module">
import './power-flow-card-plus.js';

const hass = {locale:{language:'en',number_format:'language',time_format:'language'},language:'en',localize:(k)=>k, states:{
  "sensor.inverter_power": {state:"1500", attributes:{unit_of_measurement:"W", friendly_name:"Inverter"}},
  "sensor.grid_net_power_helper": {state:"-500", attributes:{unit_of_measurement:"W", friendly_name:"Grid"}},
  "sensor.solar_plant_pv_power_helper": {state:"2000", attributes:{unit_of_measurement:"W", friendly_name:"Solar"}},
  "sensor.baterie_kw": {state:"300", attributes:{unit_of_measurement:"W", friendly_name:"Battery"}},
  "sensor.heat_pump_power": {state:"400", attributes:{unit_of_measurement:"W", friendly_name:"Čerpadlo"}},
  "sensor.heating_power": {state:"600", attributes:{unit_of_measurement:"W", friendly_name:"Topení"}},
  "sensor.ind3": {state:"200", attributes:{unit_of_measurement:"W", friendly_name:"Ind 3"}},
  "sensor.ind4": {state:"150", attributes:{unit_of_measurement:"W", friendly_name:"Ind 4"}},
}};

window.__mountCard = async (cfg, width) => {
  const c = document.getElementById('c');
  c.style.width = width + 'px';
  c.innerHTML = '';
  const card = document.createElement('power-flow-card-plus');
  card.setConfig({type: "custom:power-flow-card-plus", topology: "inverter_hub", display_zero_lines: {mode: "show"}, use_new_flow_rate_model: true, watt_threshold: 1000, ...cfg});
  card.hass = hass;
  c.appendChild(card);
  await card.updateComplete;
  await new Promise(r => setTimeout(r, 350));
};

window.__resizeCard = async (width) => {
  document.getElementById('c').style.width = width + 'px';
  await new Promise(r => setTimeout(r, 350));
};

window.__inspect = () => {
  const card = document.querySelector('power-flow-card-plus');
  const sr = card.shadowRoot;
  const flows = sr.querySelector('.flows');
  const svg = flows.querySelector('svg.flow');
  const vb = svg ? svg.viewBox.baseVal : {width: 0, height: 0};
  const fr = flows.getBoundingClientRect();
  const sx = fr.width ? vb.width / fr.width : 1, sy = fr.height ? vb.height / fr.height : 1;
  const toSvg = (el) => { if(!el) return null; const r=el.getBoundingClientRect(); return {cx:+( (r.x+r.width/2-fr.x)*sx ).toFixed(2), cy:+( (r.y+r.height/2-fr.y)*sy ).toFixed(2), r:+( (r.width/2)*sx ).toFixed(2)}; };
  const nodes = {};
  for (const name of ['home','grid','solar','battery']) {
    const el = sr.querySelector('.circle-container.'+name+' > .circle');
    nodes[name] = toSvg(el);
  }
  nodes.rightTop = toSvg(sr.querySelector('.circle-container.individual-right-top > .circle'));
  nodes.rightBottom = toSvg(sr.querySelector('.circle-container.individual-right-bottom > .circle'));
  nodes.leftTop = toSvg(sr.querySelector('.circle-container.individual-top:not(.individual-right-top) > .circle'));
  nodes.leftBottom = toSvg(sr.querySelector('.circle-container.individual-bottom:not(.individual-right-bottom) > .circle'));
  const paths = [...flows.querySelectorAll('path[id]')].map(p => {
    const d = p.getAttribute('d');
    const len = p.getTotalLength();
    const samples = [];
    const n = Math.max(30, Math.ceil(len));
    for (let i=0;i<=n;i++){ const pt=p.getPointAtLength(len*i/n); samples.push([+pt.x.toFixed(2), +pt.y.toFixed(2)]); }
    return {id:p.id, d, len:+len.toFixed(2), samples, start:samples[0], end:samples[samples.length-1]};
  });
  return {vb:{w:vb.width,h:vb.height}, nodes, paths};
};
</script></body></html>"""

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)
    def log_message(self, *a): pass

class Server(socketserver.TCPServer):
    allow_reuse_address = True

def dist(a, b): return math.hypot(a[0]-b[0], a[1]-b[1])

def angle_deg(cx, cy, x, y):
    return (math.degrees(math.atan2(y-cy, x-cx)) + 360) % 360

def check(data, label):
    issues = []
    home = data['nodes'].get('home')
    if not home:
        return {'scenario': label, 'pass': False, 'issues': ['home circle not found'], 'paths': []}
    hc, hr = (home['cx'], home['cy']), home['r']
    paths = {p['id']: p for p in data['paths']}

    for a, b, name in [('grid','home-grid','grid rails'), ('battery-home','home-battery','battery rails')]:
        if a in paths and b in paths:
            ea, eb = paths[a]['end'], paths[b]['end']
            d = dist(ea, eb)
            if d < 6:
                issues.append(f'{name} endpoints too close: {d:.2f}px')
            ysep = abs(ea[1]-eb[1])
            if ysep < 4:
                issues.append(f'{name} y separation too small: {ysep:.2f}px')
            aa = angle_deg(hc[0], hc[1], ea[0], ea[1])
            ab = angle_deg(hc[0], hc[1], eb[0], eb[1])
            sep = abs(aa-ab)
            if sep > 180: sep = 360-sep
            if sep < 8:
                issues.append(f'{name} angular separation too small: {sep:.1f}deg')
            for pid, ep in [(a, ea), (b, eb)]:
                if ep[0] > hc[0] + hr*0.15:
                    issues.append(f'{pid} endpoint not on left side: {ep}')

    # Check separation between solar and gridImport on home ring
    if 'solar' in paths and 'grid' in paths:
        d_sg = dist(paths['solar']['end'], paths['grid']['end'])
        if d_sg < 8:
            issues.append(f'solar and grid endpoints too close: {d_sg:.2f}px')

    for a, b, name in [('grid','home-grid','grid rails'), ('battery-home','home-battery','battery rails')]:
        if a in paths and b in paths:
            sa, sb = paths[a]['samples'], paths[b]['samples']
            a2 = sa[int(len(sa)*0.1):int(len(sa)*0.9)]
            b2 = sb[int(len(sb)*0.1):int(len(sb)*0.9)]
            min_d = min(dist(pa, pb) for pa in a2[::2] for pb in b2[::2])
            if min_d < 4:
                issues.append(f'{name} too close mid-path: {min_d:.2f}px')

    other_nodes = [(name, (n['cx'], n['cy']), n['r']) for name, n in data['nodes'].items() if n and name != 'home']
    for p in data['paths']:
        for i, pt in enumerate(p['samples']):
            if i < 3 or i > len(p['samples'])-4: continue
            d = dist(pt, hc)
            if d < hr - 1.5:
                issues.append(f'{p["id"]} enters inverter circle at sample {i}: d={d:.2f} r={hr}')
                break
            for name, nc, nr in other_nodes:
                if dist(pt, nc) < nr - 1.5:
                    issues.append(f'{p["id"]} enters {name} circle at sample {i}')
                    break
        if p['id'] in ('grid','home-grid','battery-home','home-battery','solar','individual-top','individual-bottom'):
            ep = p['end']
            d = dist(ep, hc)
            if abs(d-hr) > 6:
                issues.append(f'{p["id"]} end not on home ring: dist={d:.2f} r={hr} pt={ep}')

    return {'scenario': label, 'pass': len(issues)==0, 'issues': issues}

SCENARIOS = {
    "default_2ind": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům", "subtract_individual": True, "override_state": True},
            "grid": {"entity": "sensor.grid_net_power_helper", "name": "Síť"},
            "solar": {"entity": "sensor.solar_plant_pv_power_helper", "name": "Solární"},
            "battery": {"entity": "sensor.baterie_kw", "name": "Baterie"},
            "individual": [
                {"entity": "sensor.heat_pump_power", "name": "Čerpadlo"},
                {"entity": "sensor.heating_power", "name": "Topení"}
            ]
        }
    },
    "4ind": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům"},
            "grid": {"entity": "sensor.grid_net_power_helper", "name": "Síť"},
            "solar": {"entity": "sensor.solar_plant_pv_power_helper", "name": "Solární"},
            "battery": {"entity": "sensor.baterie_kw", "name": "Baterie"},
            "individual": [
                {"entity": "sensor.heat_pump_power", "name": "Čerpadlo"},
                {"entity": "sensor.heating_power", "name": "Topení"},
                {"entity": "sensor.ind3", "name": "Ind 3"},
                {"entity": "sensor.ind4", "name": "Ind 4"}
            ]
        }
    },
    "no_grid": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům"},
            "solar": {"entity": "sensor.solar_plant_pv_power_helper", "name": "Solární"},
            "battery": {"entity": "sensor.baterie_kw", "name": "Baterie"},
            "individual": [
                {"entity": "sensor.heat_pump_power", "name": "Čerpadlo"},
                {"entity": "sensor.heating_power", "name": "Topení"}
            ]
        }
    },
    "no_solar": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům"},
            "grid": {"entity": "sensor.grid_net_power_helper", "name": "Síť"},
            "battery": {"entity": "sensor.baterie_kw", "name": "Baterie"},
        }
    },
    "solar_1ind_only": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům"},
            "solar": {"entity": "sensor.solar_plant_pv_power_helper", "name": "Boiler PV"},
            "individual": [
                {"entity": "sensor.heat_pump_power", "name": "Voda"}
            ]
        }
    },
    "no_battery": {
        "entities": {
            "inverter": {"entity": "sensor.inverter_power", "name": "Střídač"},
            "home": {"name": "Dům"},
            "grid": {"entity": "sensor.grid_net_power_helper", "name": "Síť"},
            "solar": {"entity": "sensor.solar_plant_pv_power_helper", "name": "Solární"},
        }
    }
}

open('/tmp/pfc_self_check.html', 'w').write(HTML)
srv = Server(('127.0.0.1', PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

results = []
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path='/home/iuarchbtw/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell', headless=True)
    page = browser.new_page(viewport={"width": 1200, "height": 1000})
    page.goto(f'http://127.0.0.1:{PORT}/pfc_self_check.html', wait_until='load')

    for sname, scfg in SCENARIOS.items():
        for w in [280, 320, 400, 500, 800]:
            page.evaluate('([cfg, w]) => window.__mountCard(cfg, w)', [scfg, w])
            data = page.evaluate('() => window.__inspect()')
            results.append(check(data, f'{sname}@{w}'))

    # Live resize test on default_2ind: 800 -> 320 -> 500 -> 280
    page.evaluate('([cfg, w]) => window.__mountCard(cfg, w)', [SCENARIOS['default_2ind'], 800])
    for w in [320, 500, 280]:
        page.evaluate('(w) => window.__resizeCard(w)', w)
        data = page.evaluate('() => window.__inspect()')
        results.append(check(data, f'live_resize@{w}'))

    browser.close()
srv.shutdown()

failed = [r for r in results if not r['pass']]
print(json.dumps({'pass': len(failed) == 0, 'total': len(results), 'failed_count': len(failed), 'failures': failed}, indent=2))
sys.exit(0 if len(failed) == 0 else 1)
