"""Generate the offline comparison dashboard directly from the saved evidence."""

import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def data(name):
    return json.loads((ROOT / f"evidence/{name}/scored.json").read_text())["summary"]


def image(name):
    return (
        "data:image/png;base64," + base64.b64encode((ROOT / name).read_bytes()).decode()
    )


native = data("native")
four = data("checkout")
a = native["native"]["median_ms"]
b = native["blood"]["median_ms"]
assert native["blood"]["playwright"] == 24 and native["blood"]["exact"] == 0
assert four["servo"]["playwright"] == 0
html = """<!doctype html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent Browser Lab · Which browser should run the test?</title>
<style>
*{box-sizing:border-box}body{background:#e6edef;color:#0c2a36;margin:0;font:17px/1.45 "Liberation Sans",Arial,sans-serif}
main{max-width:940px;margin:20px auto}section{margin:16px 0;background:#fff;padding:30px 38px}
h1,h2,p,figure{margin:0}h1{font-size:40px;line-height:1.12;letter-spacing:-1px}
h2{letter-spacing:-.45px;line-height:1.22;font-size:27px}header{background:#102c38;color:white;padding:25px 36px 26px}
.top,.foot{display:flex;justify-content:space-between;align-items:center}
.top{color:#84e7ca;font:bold 14px/1.3 Arial;letter-spacing:1.6px;text-transform:uppercase;margin-bottom:14px}
.top span+span{color:#c7dbdf;font-weight:400}.foot{font-size:14px;line-height:1.4;background:#102c38;color:white;padding:14px 36px}
#score{background:white}.block{padding:23px 36px 18px}.kpi{display:flex;align-items:center;gap:27px;padding-bottom:18px;margin-bottom:15px;border-bottom:1px solid #dae4e6}
.kpi strong{font-size:62px;line-height:1;font-weight:700;letter-spacing:-2px;color:#00785e}.kpi b{font-size:21px}
.kpi div{line-height:1.38;color:#36575f}.kpi b{color:#102c38;display:block}
.time{display:grid;align-items:center;grid-template-columns:239px 1fr 115px;gap:8px;margin:11px 0;font-size:19px}
.time b{text-align:right;font-variant-numeric:tabular-nums}.track{height:20px;background:#edf3f3;border-radius:3px}
.track i{width:var(--pct);display:block;background:#00896f;height:100%;border-radius:3px}.track .ref{background:#385d92}
.mini{font-size:15px;color:#50666c;margin-top:12px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:15px}
.tile{padding:14px 18px 16px;background:#e5f4ef;border-top:3px solid #138269}.tile+div{background:#fcf0e8;border-color:#bf6130}
.tiles{padding:0 36px 21px}.tile b{font-size:20px;display:block;color:#02694f;margin-bottom:3px}.tile+div b{color:#913712}
.tile span{display:block;line-height:1.38}.sub{color:#3b555c;margin-top:10px}
.small{color:#036852;font-size:14px;letter-spacing:1.3px;text-transform:uppercase;font-weight:bold;margin-bottom:8px}
figure img{width:100%;display:block;border:1px solid #d2dfdd;border-radius:6px}
figcaption{font-weight:700;margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:16px;margin-top:15px;white-space:nowrap}
td,th{text-align:right;padding:10px 12px;border-bottom:1px solid #dde6e8}
td:first-child,th:first-child{text-align:left}th{background:#edf3f5}
.scroll{overflow:auto}.tabs{display:flex;gap:6px;margin:19px 0 6px;flex-wrap:wrap}
button{font:600 16px Arial;padding:10px 17px;border:none;cursor:pointer;color:#28424c;background:#e2ebed;border-radius:5px}
button[aria-pressed=true]{color:white;background:#163d4d}.view[hidden]{display:none}
.note{padding:13px 15px;background:#f2f6f7;margin-top:16px;color:#25424f}li{margin:10px 0}summary{cursor:pointer;font-weight:bold}
details{margin-top:15px}a{color:#215b8c}
@media(max-width:760px){main{margin:0 auto}section,.block,header,.foot{padding:20px}.tiles{padding:0 20px 20px}.pair{grid-template-columns:1fr}.kpi{flex-wrap:wrap;gap:7px}.kpi strong{font-size:50px}
h1{font-size:33px}.time{grid-template-columns:1fr 105px;font-size:17px;gap:4px}.time .track{grid-column:1/-1;grid-row:2;height:13px}.top{font-size:11px;gap:8px}.top span+span{text-align:right}h2{font-size:24px}}
@media print{.view[hidden]{display:block}main{margin:0}.tabs{display:none}*{print-color-adjust:exact}section{break-inside:avoid}}
</style></head><body><main><article id="score">
<header><div class="top"><span>Agent Browser Lab</span><span>Blood Browser &nbsp; / &nbsp; Verdict</span></div>
<h1>Use Blood. Keep Chromium for final checks.</h1></header>
<div class="block">"""
html += f"""<div class="kpi"><strong>{a / b:.2f}×</strong><div><b>Almost 10× on one local web app</b>
Open the page, choose a site, save it, verify the server record<br>and return a screenshot.</div></div>"""
for name, value, cls in [
    ("Blood · direct", b, ""),
    ("Chromium · Playwright", a, "ref"),
]:
    html += f'<div class="time"><span>{name}</span><div class="track"><i class="{cls}" style="--pct:{100 * value / a:.3f}%"></i></div><b>{value:.1f} ms</b></div>'
html += """<div class="mini">Median of 24 runs per setup. Both browsers were open. Image scoring ran after timing.</div></div>
<div class="pair tiles"><div class="tile"><b>24 / 24 &nbsp; Images accepted</b><span>Blood saved the right record every time. Playwright accepted every screenshot, though none matched pixel for pixel.</span></div><div class="tile"><b>3 / 3 &nbsp; Unwanted clicks</b><span>In a separate keyboard test, releasing Space clicked Pause in Blood. Chromium and Servo left it alone.</span></div></div>
<div class="foot">Shared Linux cloud · One CPU for the save test · Blood 0.1.3 · Chromium 156 · Playwright 1.62 · Servo 0.9.0</div>
</article>
<section><div class="small">01 &nbsp; / &nbsp; Compare real captures</div><h2>What did the agent actually get?</h2>
<div class="tabs" role="group" aria-label="Screenshot examples">"""
views = [
    (
        "Blood save",
        "Chromium · saved",
        "Blood · saved",
        "evidence/native/0-0-native-6.png",
        "evidence/native/0-0-blood-6.png",
        "The server and page agree on River Bend. Playwright’s default comparison flagged zero pixels. A strict pixel test still sees differences in text edges.",
    ),
    (
        "Servo save",
        "Chromium · saved",
        "Servo · saved",
        "evidence/checkout/0-0-chromium-6.png",
        "evidence/checkout/0-0-servo-6.png",
        "Servo also saved the correct record. Playwright flagged 2,042 of 576,000 pixels in every pair for this page. The screenshot comparison caught a visual difference.",
    ),
    (
        "Pause key",
        "Chromium · no click",
        "Blood · Pause clicked",
        "evidence/keyboard/chromium-candidate-surface-to-pause-repeat-up.png",
        "evidence/keyboard/blood-candidate-surface-to-pause-repeat-up.png",
        "Look at the last button click in the lower right. We held Space on the control surface, pressed Tab twice to reach Pause, repeated Space and released it. Each engine was tested three times on this sequence.",
    ),
]
for i, (name, *_) in enumerate(views):
    html += f'<button aria-controls="v{i}" aria-pressed="{str(i == 0).lower()}">{name}</button>'
html += "</div>"
for i, (_, left, right, file1, file2, caption) in enumerate(views):
    html += f'<div class="view" id="v{i}"><div class="pair">'
    for label, f in [(left, file1), (right, file2)]:
        html += f'<figure><figcaption>{label}</figcaption><img src="{image(f)}" alt="{label}"></figure>'
    html += f'</div><p class="sub">{caption}</p></div>'
html += """</section>
<section><div class="small">02 &nbsp; / &nbsp; Separate comparison</div><h2>How much did the choice of browser matter?</h2>
<p class="sub">The headline compares two complete setups. In a second run, we connected to both browsers directly. The speedup was """
html += f"<strong>{four['chromium']['median_ms'] / four['blood']['median_ms']:.1f}×</strong>."
html += f" Using Playwright over the remote connection with Chromium put Blood’s lead at {four['playwright']['median_ms'] / four['blood']['median_ms']:.1f}×.</p>"
html += """<div class="scroll"><table><thead><tr><th>Setup</th><th>Median</th><th>Slow run¹</th><th>Correct saves</th><th>Images accepted²</th></tr></thead><tbody>"""
for engine, name in [
    ("blood", "Blood · direct"),
    ("servo", "Servo · WebDriver"),
    ("chromium", "Chromium · direct"),
    ("playwright", "Chromium · Playwright over CDP"),
]:
    vals = four[engine]
    passes = str(vals["playwright"]) + "/24" if "playwright" in vals else "Reference"
    html += f"<tr><td>{name}</td><td>{vals['median_ms']:.1f} ms</td><td>{vals['p95_ms']:.1f} ms</td><td>{vals['n']}/24</td><td>{passes}</td></tr>"
html += """</tbody></table></div><p class="mini">¹ The 95th percentile is the second slowest run out of 24. ² Playwright’s default comparison against direct Chromium. Servo uses a different automation protocol. Each row repeated one page, with identical images within each setup.</p>
<details><summary>What the clock includes</summary><p class="sub">Every launch had one warm-up and six measured visits, repeated four times in rotating order. The in-memory server started with no record for each visit. We timed navigation, two clicks, page updates, an HTTP save and readback, a server-side check and PNG retrieval. Browser startup, image scoring, server setup, model calls and external internet time are outside this comparison. The separate headline test used Playwright’s ordinary Chromium launch.</p><p class="sub">The direct client sends browser commands and checks the target’s center. Playwright’s locators also wait for the button to be ready. The two methods can behave differently if the page moves. The result reflects both the browser and the driver.</p></details></section>
<section><div class="small">03 &nbsp; / &nbsp; Product decision</div>
<h2>One tool for agents, with a choice of engines</h2>
<p class="sub">Offer the same command for fast feedback and for comparisons against Chromium. Only approve a workflow when the correct record, actions, saved state and required screenshots all agree.</p>
<ul><li><b>Use Blood</b> for tested reads and stable local pages. A separate 933-page link crawl took 6.26 seconds against Chromium’s 39.27 seconds.</li>
<li><b>Keep Chromium and Playwright</b> for final browser checks. When a list moved, coordinate clicks picked the wrong row in all six trials on each browser. Playwright’s named button lookup picked correctly in all six.</li>
<li><b>Keep Servo as a comparison.</b> The Rust engine handled the tested key sequence correctly. Its screenshot failed on this app.</li>
<li><b>Measure the driver separately.</b> On Blood, C++ took 13.30 ms and direct JavaScript 14.04 ms for a click and a 12-field update. Rattle has no measured result.</li></ul>
<div class="note">Next, repeat the comparison on representative local apps, including changing layouts, keyboard navigation and media. Require zero wrong actions. Retain Chromium for every workflow with a known mismatch.</div>
</section></main>
<script>
const btns=[...document.querySelectorAll("button")], views=[...document.querySelectorAll(".view")];
function show(i){btns.forEach((b,j)=>b.setAttribute("aria-pressed",String(i===j)));views.forEach((v,j)=>v.hidden=i!==j)}
btns.forEach((b,i)=>b.onclick=()=>show(i));show(0);
</script></body></html>"""
(ROOT / "docs/report.html").write_text(html)
