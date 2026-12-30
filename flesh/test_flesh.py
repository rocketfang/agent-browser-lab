"""Exercise MCP and the failure boundaries with a separate local page. No saves."""
import base64
import hashlib
import json
import struct
import subprocess
import unittest
import zlib

from build import BROWSER_VERSION, OUTPUT, PROFILES, ROOT, source_id
from client import META, instance, process_sample
from fixture import serve, strict_json
from verify import apply, button

PAGE = b"""<!doctype html><meta charset="utf-8"><title>Assignments</title>
<input id="field" aria-label="Team" value="Old"><button id="select">Select</button>
<button id="blocked" disabled>Unavailable</button><output id="state">Original</output>
<script>
const msg = document.querySelector('#state');
document.querySelector('#select').onclick = () => msg.textContent = document.querySelector('#field').value;
</script>"""


class NativeTests(unittest.TestCase):
    def test_ordered_text_reads_and_action_boundaries(self):
        with serve() as site, instance(site.origin, "fields") as (client, _):
            site.page = ("""<!doctype html><meta charset="utf-8"><title>Assignments</title>
                <button id="go">Advance</button><output id="state">Start</output><output id="empty"></output>
                <span id="label">São <b>午</b> "17"</span><p id="at"></p><p id="over"></p>
                <script>
                document.getElementById("at").textContent = "á".repeat(2048);
                document.getElementById("over").textContent = "á".repeat(2049);
                let count = 0;
                document.getElementById("go").onclick = () => {
                    document.getElementById("state").textContent = String(++count);
                };
                </script>""").encode()
            client.initialize()
            url, ledger = site.issue(None)
            first = client.send([{"op": "goto", "url": url}], "full")
            self.assertTrue(first["ok"], first)
            selectors = ["#label", "#empty", "#absent", "#state", "#label"]
            self.assertEqual(client.texts(selectors, modern=True)[0], ['São 午 "17"', "", None, "Start", 'São 午 "17"'])
            self.assertEqual(client.texts(["#at"] * 16)[0], ["á" * 2048] * 16)
            for invalid in [[], ["#go"] * 65, ["#go", "["], ["#go", 1], ["a" * 2049]]:
                client.request("tools/call", dict(name="flesh_read", arguments=dict(selectors=invalid)), error=-32602)
            for keys, index, message in [(["#label", "output"], 1, "ambiguous target"),
                                         (["#over"], 0, "text limit"), (["#at"] * 17, 16, "text limit")]:
                result, _ = client.request("tools/call", dict(name="flesh_read", arguments=dict(selectors=keys)))
                self.assertTrue(result["isError"])
                self.assertEqual(strict_json(result["content"][0]["text"]), dict(ok=False, index=index, error=message))
            # Reading text never consumes a new delta revision.
            delta = client.send([], "delta")["observation"]
            self.assertEqual(delta, dict(kind="delta", base=1, revision=2))
            click = dict(op="click", selector="#go")
            bad = dict(actions=[click], selectors=["#state", "["], operationId="batch")
            client.request("tools/call", dict(name="flesh_step", arguments=bad), error=-32602)
            self.assertEqual(client.texts(["#state"])[0], ["Start"])
            ok = client.send([click], "none", selectors=["#state", "#missing"], operation_id="batch")
            self.assertEqual((ok["completed"], ok["texts"]), (1, ["1", None]))
            failed = client.send([click], "none", operation_id="ambiguous", selectors=["#state", "output"])
            self.assertEqual((failed["completed"], failed["error"], failed["retrySafe"]),
                             (1, "read index 1: ambiguous target", False))
            client.request("tools/call", dict(name="flesh_step", arguments=dict(actions=[click],
                           operationId="ambiguous", selectors=["#state"])), error=-32600)
            self.assertEqual(client.texts(["#state"])[0], ["2"])
            self.assertEqual(client.send([], "delta")["observation"]["revision"], 1)
            self.assertEqual(ledger["submitted"], [])

    def test_responsive_viewport_survives_reset(self):
        with serve() as site:
            site.page = b"""<!doctype html><title>Assignments</title>
                <style>#small{display:none} @media (max-width:480px){#small{display:block}#large{display:none}}</style>
                <button id="small">Narrow</button><button id="large">Wide</button><output></output>
                <script>document.querySelector("output").textContent = window.innerWidth + "x" + window.innerHeight;</script>"""
            for width, height in [(390, 844), (960, 600)]:
                size = f"{width}x{height}"
                visible, hidden = ("#small", "#large") if width < 480 else ("#large", "#small")
                with instance(site.origin, f"size-{size}", viewport=size) as (client, _):
                    client.initialize()
                    for reset in (False, True):
                        url, _ = site.issue(None)
                        ready = client.send([dict(op="goto", url=url), dict(op="expectVisible", selector=visible),
                                             dict(op="expectHidden", selector=hidden)], "full", reset=reset,
                                            selectors=["output"])
                        self.assertTrue(ready["ok"], ready)
                        self.assertEqual(ready["texts"], [size])
                        result, _ = client.request("tools/call", dict(name="flesh_screenshot", arguments={}))
                        self.assertFalse(result["isError"])
                        data = base64.b64decode(result["content"][0]["data"], validate=True)
                        self.assertEqual(struct.unpack_from(">II", data, 16), (width, height))

    def test_duplicate_dispatch_never_reaches_the_page(self):
        with serve() as site, instance(site.origin, "duplicate") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <button onclick="document.getElementById('count').textContent=String(++n)">Add</button>
                <output id="count">0</output><script>let n=0;</script>"""
            client.initialize()
            url, ledger = site.issue(None)
            self.assertTrue(client.send([{"op": "goto", "url": url}], "none")["ok"])
            args = {"operationId": "one", "actions": [{"op": "click", "selector": "button"}]}
            params = {"name": "flesh_step", "arguments": args}
            first, _ = client.request("tools/call", params)
            self.assertFalse(first["isError"])
            # A new RPC id for the same operation must not increment the counter.
            client.request("tools/call", params, error=-32600)
            checked = client.send([{"op": "expectText", "selector": "#count", "value": "1"}], "none")
            self.assertTrue(checked["ok"], checked)
            # Keep a failed operation ID even when the earlier step did take effect.
            partial = {"operationId": "two", "actions": [*args["actions"], {"op": "click", "selector": "#absent"}]}
            receipt = client.send(partial["actions"], "none", operation_id="two")
            self.assertEqual((receipt["ok"], receipt["completed"], receipt["retrySafe"]), (False, 1, False))
            client.request("tools/call", {"name": "flesh_step", "arguments": partial}, error=-32600)
            checked = client.send([{"op": "expectText", "selector": "#count", "value": "2"}], "none")
            self.assertTrue(checked["ok"], checked)
            other, _ = site.issue(None)
            self.assertTrue(client.send([{"op": "goto", "url": other}], "none", reset=True)["ok"])
            client.request("tools/call", params, error=-32600)
            self.assertTrue(client.send([{"op": "expectText", "selector": "#count", "value": "0"}], "none")["ok"])
            self.assertEqual(ledger["submitted"], [])

    def test_frame_stability_and_navigation(self):
        with serve() as site, instance(site.origin, "frames") as (client, _):
            start, first = site.issue(None)
            next_url, second = site.issue(None)
            site.page = f"""<!doctype html><title>Assignments</title>
                <button id="start">Start</button>
                <button id="go" style="position:relative;left:0px">Moving</button>
                <output id="status">Ready</output>
                <a href="{next_url}">Continue</a>
                <script>
                let ticks = 0;
                const btn = document.getElementById('go');
                function move() {{
                    ticks += 1;
                    btn.setAttribute('style', 'position:relative;left:' + (12 * ticks) + 'px');
                    if (ticks < 4) requestAnimationFrame(move);
                }}
                document.getElementById('start').onclick = () => requestAnimationFrame(move);
                btn.onclick = () => document.getElementById('status').textContent =
                    ticks === 4 ? 'Settled' : 'Early';
                </script>""".encode()
            client.initialize()
            opened = client.send([{"op": "goto", "url": start}], "full")
            moving = button(apply(None, opened["observation"]), "Moving")[1]
            result = client.send([{"op": "click", "selector": "#start"},
                                  {"op": "click", "ref": moving},
                                  {"op": "expectText", "selector": "#status", "value": "Settled"}], "delta")
            self.assertTrue(result["ok"], result)
            site.page = b"<!doctype html><title>Assignments</title><button id='next'>Moving</button>"
            navigated = client.send([{"op": "click", "role": "link", "name": "Continue"},
                                     {"op": "expectVisible", "selector": "#next"}], "delta")
            self.assertTrue(navigated["ok"], navigated)
            observed = navigated["observation"]
            self.assertEqual((observed["kind"], observed["revision"]), ("full", 1))
            self.assertNotEqual(button(apply(None, observed), "Moving")[1], moving)
            stale = client.send([{"op": "click", "ref": moving}], "none")
            self.assertEqual((stale["ok"], stale["error"]), (False, "stale reference"))
            self.assertEqual((first["visits"], second["visits"]), (1, 1))

    def test_pointer_replacement_cannot_redirect_the_gesture(self):
        # A last-moment hit test before the call is insufficient. Change the
        # recipient from inside the event itself, at the very same position.
        with serve() as site, instance(site.origin, "gesture") as (client, _):
            client.initialize()
            for trigger, retain_child in [("mouseover", False), ("mousedown", False),
                                          ("click", False), ("click", True)]:
                with self.subTest(trigger=trigger, retain_child=retain_child):
                    site.page = f"""<!doctype html><title>Assignments</title>
                        <style>button {{width:120px;height:50px}} span {{display:block;line-height:36px}}</style>
                        <button id="first"><span>Choose</span></button><button id="tail">Later</button>
                        <output id="original">0</output><output id="decoy">0</output>
                        <output id="replaced">0</output><output id="later">0</output>
                        <script>
                        const id = k => document.getElementById(k);
                        const button = id('first');
                        button.onclick = () => id('original').textContent = '1';
                        id('tail').onclick = () => id('later').textContent = '1';
                        button.addEventListener('{trigger}', () => {{
                            const replacement = button.cloneNode(true);
                            replacement.onclick = () => id('decoy').textContent = '1';
                            if ({json.dumps(retain_child)}) replacement.replaceChildren(button.firstElementChild);
                            button.replaceWith(replacement);
                            id('replaced').textContent = '1';
                        }});
                        </script>""".encode()
                    url, _ = site.issue(None)
                    opened = client.send([dict(op="goto", url=url)], "full", reset=True)
                    key = button(apply(None, opened["observation"]), "Choose")[1]
                    operation = "dblclick" if trigger == "click" else "click"
                    result = client.send([dict(op=operation, ref=key), dict(op="click", selector="#tail")], "delta",
                                         operation_id=f"{trigger}-{retain_child}")
                    self.assertEqual((result["ok"], result["completed"], result["retrySafe"]), (False, 0, False))
                    fields, _ = client.texts(["#replaced", "#original", "#decoy", "#later"])
                    self.assertEqual(fields, ["1", "1" if trigger == "click" else "0", "0", "0"])
                    page = client.send([], "full")["observation"]
                    self.assertNotEqual(button(apply(None, page), "Choose")[1], key)

    def test_reset_discards_origin_state(self):
        with serve() as site, instance(site.origin, "storage") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <output id="start">Unknown</output><output id="end">Unknown</output>
                <script>
                function read() {
                    return [document.cookie, localStorage.getItem("draft"),
                        sessionStorage.getItem("edit")].join("|");
                }
                document.getElementById("start").textContent = read();
                document.cookie = "status=local; path=/";
                localStorage.setItem("draft", "river");
                sessionStorage.setItem("edit", "bend");
                document.getElementById("end").textContent = read();
                </script>"""
            client.initialize()
            for _ in range(2):
                url, ledger = site.issue(None)
                result = client.send([
                    {"op": "goto", "url": url},
                    {"op": "expectText", "selector": "#start", "value": "||"},
                    {"op": "expectText", "selector": "#end", "value": "status=local|river|bend"},
                ], "none", reset=True)
                self.assertTrue(result["ok"], result)
                self.assertFalse(ledger["cookie"])

    def test_declared_cssom_profile(self):
        profile = subprocess.check_output([OUTPUT, "--version"], text=True).split()[-1]
        self.assertIn(profile, PROFILES)
        with serve() as site, instance(site.origin, "cssom") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <button id="target">Check</button><output id="status">Unknown</output>
                <script>
                const btn = document.getElementById("target");
                const report = document.getElementById("status");
                try {
                    btn.style.left = "12px";
                    report.textContent = btn.style.left;
                } catch (e) { report.textContent = e.message; }
                </script>"""
            url, _ = site.issue(None)
            client.initialize()
            expected = "12px" if profile in ("full", "grouped") else "Unsupported API in Flesh forms"
            result = client.send([{"op": "goto", "url": url},
                                  {"op": "expectText", "selector": "#status", "value": expected}], "none")
            self.assertTrue(result["ok"], result)
            if profile in ("full", "grouped"):
                self._exercise_platform(client, site)

    def _exercise_platform(self, client, site):
        site.page = b"""<!doctype html><title>Assignments</title>
            <button id="render">Render</button><canvas id="plot" width="2" height="2"></canvas>
            <output id="pixel"></output><output id="api"></output><output id="layout"></output>
            <output id="changed"></output><output id="timing"></output>
            <script>
            const byId = id => document.getElementById(id);
            const start = performance.now();
            const observer = new MutationObserver(() => {
                byId('changed').textContent = 'Observed';
                observer.disconnect();
            });
            observer.observe(byId('pixel'), {childList:true});
            byId('render').onclick = () => {
                byId('timing').textContent = performance.now() >= start ? 'OK' : 'Clock error';
                const ctx = byId('plot').getContext('2d');
                ctx.fillStyle = '#0066ff';
                ctx.fillRect(0, 0, 2, 2);
                byId('pixel').textContent = Array.from(ctx.getImageData(0, 0, 1, 1).data).join(',');
                const box = byId('render').getBoundingClientRect();
                byId('layout').textContent = box.width > 0 && box.height > 0 ? 'Measured' : 'Empty';
                const req = new XMLHttpRequest();
                req.open('GET', 'read');
                req.onload = () => byId('api').textContent = req.status + ' ' + req.responseText;
                req.send();
            };
            </script>"""
        url, ledger = site.issue(None)
        result = client.send([
            {"op": "goto", "url": url}, {"op": "click", "role": "button", "name": "Render"},
            {"op": "expectText", "selector": "#timing", "value": "OK"},
            {"op": "expectText", "selector": "#pixel", "value": "0,102,255,255"},
            {"op": "expectText", "selector": "#layout", "value": "Measured"},
            {"op": "expectText", "selector": "#changed", "value": "Observed"},
            {"op": "expectText", "selector": "#api", "value": "200 Missing"},
        ], "none", reset=True)
        self.assertTrue(result["ok"], result)
        self.assertEqual((ledger["visits"], ledger["reads"], ledger["writes"]), (1, 1, []))

    def test_held_space_across_focus_changes(self):
        # Same control panel as the original keyboard case. Append only
        # initialization and a readout of what the page itself received.
        panel = (ROOT / "benchmarks/servo/panel.html").read_bytes()
        self.assertEqual(hashlib.sha256(panel).hexdigest(),
                         "bdbe8895c67dcccd2a55da611884b81805812abaa11d09e1db12a82f0c3a8ada")
        readout = b"""<output id="observed"></output><output id="total">0</output>
            <script>
            prepare(false);
            const seenKeys = [];
            for (const which of ['keydown', 'keyup']) {
                window.addEventListener(which, event => {
                    seenKeys.push([event.type, event.target.id, event.code, +event.isTrusted,
                        +event.repeat, +event.defaultPrevented].join('/'));
                    byId('observed').textContent = seenKeys.join(' ');
                });
            }
            window.addEventListener('click', () => byId('total').textContent = clicks.length);
            </script>"""
        held = [{"type": "down", "key": "Space"}]
        release = [{"type": "up", "key": "Space"}]
        tab = [{"type": "down", "key": "Tab"}, {"type": "up", "key": "Tab"}]
        trace = ("keydown/surface/Space/1/0/1 keydown/surface/Tab/1/0/0 keyup/mute/Tab/1/0/0 "
                 "keydown/mute/Tab/1/0/0 keyup/pause/Tab/1/0/0 keydown/pause/Space/1/1/1 keyup/pause/Space/1/0/0")
        sequence = dict(op="keySequence", selector="#surface", events=held + tab + tab + held + release)
        with serve() as site, instance(site.origin, "held") as (client, _):
            site.page = panel + readout
            client.initialize()
            for visit in range(3):
                url, ledger = site.issue(None)
                go = dict(op="goto", url=url)
                if visit == 0:
                    for invalid in (held, release, held + release + release, tab * 17):
                        client.request("tools/call", {"name": "flesh_step", "arguments": {
                            "actions": [go, {**sequence, "events": invalid}]}}, error=-32602)
                    self.assertEqual(ledger["visits"], 0)
                result = client.send([
                    go, sequence, {"op": "expectFocused", "selector": "#pause"},
                    {"op": "expectText", "selector": "#keys", "value": "None"},
                    {"op": "expectText", "selector": "#clicked", "value": "None"},
                    {"op": "expectText", "selector": "#total", "value": "0"},
                    {"op": "expectText", "selector": "#observed", "value": trace},
                    # Legitimate Space press and repeat on Pause must still click exactly once.
                    {**sequence, "selector": "#pause", "events": held + held + release},
                    {"op": "expectText", "selector": "#clicked", "value": "pause"},
                    {"op": "expectText", "selector": "#total", "value": "1"},
                ], "none", reset=True)
                self.assertTrue(result["ok"], result)
                self.assertEqual((ledger["visits"], ledger["submitted"]), (1, []))

    def test_canceled_space_never_activates_a_button(self):
        with serve() as site, instance(site.origin, "cancellation") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <button id="allow">Normal</button><button id="block">Cancel down</button>
                <button id="up">Cancel up</button><button id="move">Move focus</button>
                <output id="status">Ready</output>
                <script>
                const byId = id => document.getElementById(id);
                const clicks = [];
                byId('block').onkeydown = event => event.preventDefault();
                byId('up').onkeyup = event => event.preventDefault();
                byId('move').onkeydown = () => byId('allow').focus();
                for (const btn of document.querySelectorAll('button')) {
                    btn.onclick = () => {
                        clicks.push(btn.id);
                        byId('status').textContent = clicks.join(',');
                    };
                }
                </script>"""
            url, ledger = site.issue(None)
            client.initialize()
            actions = [{"op": "goto", "url": url}]
            for target in ("#allow", "#up", "#move", "#block"):
                actions.extend([{"op": "press", "selector": target, "value": "Space"},
                                {"op": "expectText", "selector": "#status", "value": "allow"}])
            result = client.send(actions, "none")
            self.assertTrue(result["ok"], result)
            self.assertFalse(ledger["submitted"])

    def test_hover_double_click_and_keyboard(self):
        with serve() as site, instance(site.origin, "keyboard") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <input id="field" value="Old"><button id="target">Test</button><output id="status">Ready</output>
                <script>
                const btn = document.getElementById("target");
                const report = document.getElementById("status");
                btn.onmouseover = () => report.textContent = "Hovered";
                btn.ondblclick = () => report.textContent = "Double";
                </script>"""
            url, ledger = site.issue(None)
            client.initialize()
            result = client.send([
                {"op": "goto", "url": url},
                {"op": "hover", "selector": "#target"},
                {"op": "expectText", "selector": "#status", "value": "Hovered"},
                {"op": "dblclick", "selector": "#target"},
                {"op": "expectText", "selector": "#status", "value": "Double"},
                {"op": "fill", "selector": "#field", "value": "abc"},
                {"op": "press", "selector": "#field", "value": "ArrowLeft"},
                {"op": "press", "selector": "#field", "value": "Backspace"},
                {"op": "expectValue", "selector": "#field", "value": "ac"},
                {"op": "fill", "selector": "#field", "value": ""},
                {"op": "expectValue", "selector": "#field", "value": ""},
            ], "none")
            self.assertTrue(result["ok"], result)
            self.assertEqual(ledger["submitted"], [])

    def test_role_locators_and_waiting(self):
        with serve() as site, instance(site.origin, "labels") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <label for="code">Team   code</label><input id="code" value="Old">
                <span id="send">Send</span> <span id="now">now</span>
                <button aria-labelledby="send now" disabled id="go">Ready</button>
                <button>Same</button><button>Same</button>
                <output id="status">Draft</output><script>
                const field = document.getElementById("code"), go = document.getElementById("go");
                field.oninput = () => setTimeout(() => go.disabled = false, 100);
                go.onclick = () => {
                    document.getElementById("status").textContent = field.value;
                    go.hidden = true;
                };
                </script>"""
            url, _ = site.issue(None)
            client.initialize()
            first = client.send([{"op": "goto", "url": url}], "full")
            state = apply(None, first["observation"])
            before, _ = button(state, "Send now")
            self.assertTrue(state[1]["elements"][before]["disabled"])
            press = dict(op="click", role="button", name="Send now")
            for bad in ({**press, "selector": "#go"}, {"op": "click", "role": "button"},
                        {"op": "click", "name": "Send now"}, {**press, "role": "unsupported"}):
                client.request("tools/call", {"name": "flesh_step", "arguments": {"actions": [bad]}}, error=-32602)
            ambiguous = client.send([{**press, "name": "Same"}], "none")
            self.assertEqual((ambiguous["ok"], ambiguous["error"]), (False, "ambiguous target"))
            field = dict(role="textbox", name="Team code", value="São 42")
            result = client.send([
                {"op": "expectVisible", "selector": "#code"}, dict(op="fill", **field),
                dict(op="expectValue", **field), press,
                {"op": "expectHidden", "selector": "#go"},
                {"op": "expectText", "selector": "#status", "value": field["value"]},
            ], "full", modern=True)
            self.assertTrue(result["ok"], result)
            self.assertNotIn("Send now", [item["name"] for item in result["observation"]["page"]["elements"]])

    def test_screenshot(self):
        with serve() as site, instance(site.origin, "screenshot") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title><style>html { background:#2468ac }</style>
                <button onclick="document.documentElement.setAttribute('style','background:#a02044')">Change</button>"""
            url, _ = site.issue(None)
            client.initialize()
            self.assertTrue(client.send([{"op": "goto", "url": url}], "full")["ok"])
            request = dict(name="flesh_screenshot", arguments={})
            client.request("tools/call", {**request, "arguments": {"path": "out.png"}}, error=-32602)
            for i, rgb in enumerate((b"\x24\x68\xac", b"\xa0\x20\x44")):
                if i:
                    self.assertTrue(client.send([{"op": "click", "selector": "button"}], "none")["ok"])
                result, _ = client.request("tools/call", request, modern=bool(i))
                self.assertFalse(result["isError"], result)
                image, = result["content"]
                self.assertEqual((image["type"], image["mimeType"]), ("image", "image/png"))
                png = base64.b64decode(image["data"], validate=True)
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack_from(">II", png, 16), (1280, 720))
                at, compressed = 8, bytearray()
                while at < len(png):
                    size, kind = struct.unpack_from(">I4s", png, at)
                    end = at + 8 + size
                    self.assertEqual(zlib.crc32(png[at + 4:end]), struct.unpack_from(">I", png, end)[0])
                    if kind == b"IDAT":
                        compressed.extend(png[at + 8:end])
                    at = end + 4
                self.assertEqual((at, kind), (len(png), b"IEND"))
                # The predictor is zero for the top left pixel in every PNG filter.
                self.assertEqual(zlib.decompress(compressed)[1:4], rgb)

    def test_event_loop_and_hit_testing(self):
        with serve() as site, instance(site.origin, "actions") as (client, _):
            site.page = b"""<!doctype html><title>Assignments</title>
                <div style="position:relative;width:160px;height:70px">
                    <button id="behind" onclick="fail()">Hidden by overlay</button>
                    <div style="position:absolute;inset:0;background:black;z-index:5"></div>
                </div>
                <button hidden id="invisible" onclick="fail()">Invisible</button>
                <button id="start">Start</button><output id="state">Ready</output>
                <script>
                const statusNode = document.getElementById("state");
                function fail() { statusNode.textContent = "Unexpected"; document.title = "Unexpected"; }
                document.getElementById("start").onclick = () => setTimeout(() => {
                    const b = document.createElement("button");
                    b.id = "dynamic"; b.textContent = "Continue";
                    b.onclick = () => Promise.resolve().then(() => statusNode.textContent = "Done");
                    document.body.append(b);
                }, 40);
                </script>"""
            url, ledger = site.issue(None)
            client.initialize()
            opened = client.send([{"op": "goto", "url": url}], "full", reset=True)
            page = apply(None, opened["observation"])[1]
            self.assertNotIn("Invisible", [item["name"] for item in page["elements"]])
            for target in ("#behind", "#invisible"):
                refused = client.send([{"op": "click", "selector": target}], "none")
                self.assertEqual((refused["ok"], refused["completed"]), (False, 0))
            result = client.send([
                {"op": "expectText", "selector": "#state", "value": "Ready"},
                {"op": "click", "selector": "#start"},
                {"op": "click", "selector": "#dynamic"},
                {"op": "expectText", "selector": "#state", "value": "Done"}
            ], "full")
            self.assertTrue(result["ok"], result)
            button(apply(None, result["observation"]), "Continue")
            self.assertFalse(ledger["submitted"])

    def test_page_fetch_confined_to_origin(self):
        with serve() as site, serve() as other, instance(site.origin, "origins") as (client, _):
            forbidden, record = other.issue(None)
            site.page = f"""<!doctype html><title>Assignments</title>
                <output id="state">Pending</output><script>
                fetch({json.dumps(forbidden + "read")}).then(
                    () => document.getElementById("state").textContent = "Escaped",
                    () => document.getElementById("state").textContent = "Blocked");
                </script>""".encode()
            url, ledger = site.issue(None)
            client.initialize()
            result = client.send([{"op": "goto", "url": url},
                                  {"op": "expectText", "selector": "#state", "value": "Blocked"}], "none")
            self.assertTrue(result["ok"], result)
            self.assertEqual((ledger["visits"], record["visits"], record["reads"]), (1, 0, 0))

    def test_observation_bounds(self):
        with serve() as site, instance(site.origin, "bounds") as (client, _):
            site.page = ("<!doctype html><title>Assignments</title>"
                         '<input type="password" value="not-for-observation">'
                         "<button>" + "á午" * 90 + "</button>" +
                         "".join(f"<button>Choice {i}</button>" for i in range(105))).encode()
            url, _ = site.issue(None)
            client.initialize()
            opened = client.send([{"op": "goto", "url": url}], "full", reset=True)
            page = opened["observation"]["page"]
            self.assertTrue(page["truncated"])
            self.assertNotIn("not-for-observation", json.dumps(page))
            self.assertEqual(len(page["elements"]), 100)
            self.assertEqual(len({e["ref"] for e in page["elements"]}), 100)
            first = next(e for e in page["elements"] if e["role"] == "button")
            self.assertTrue(first["name"].startswith("á午"))
            self.assertLessEqual(len(first["name"].encode()), 160)

    def test_standalone(self):
        kind = subprocess.check_output(["/usr/bin/file", OUTPUT], text=True)
        self.assertIn("Mach-O 64-bit executable arm64", kind)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", OUTPUT], check=True)
        linked = subprocess.check_output(["/usr/bin/otool", "-L", OUTPUT], text=True).splitlines()[1:]
        self.assertTrue(linked)
        for library in linked:
            self.assertTrue(library.strip().startswith(("/usr/lib/", "/System/Library/")), library)
        self.assertNotIn(b"FLESH_BUILD_MEMORY_FD", OUTPUT.read_bytes())
        imports = subprocess.check_output(["/usr/bin/nm", "-u", OUTPUT], text=True).split()
        self.assertIn("_malloc", imports)
        self.assertNotIn("_malloc_zone_from_ptr", imports)
        notices = subprocess.check_output([OUTPUT, "--notices"], text=True)
        for marker in ("Apache License", "Thimorrow", "Blood Browser", "SIL OPEN FONT LICENSE"):
            self.assertIn(marker.lower(), notices.lower())

    def test_cli(self):
        out = subprocess.check_output([OUTPUT, "--version"], text=True)
        self.assertIn(f"flesh 0.1.0 (Blood Browser {BROWSER_VERSION}) {source_id()} ", out)
        for value in ["http://localhost:8000", "http://127.0.0.1:0", "http://127.0.0.1:8000/other",
                      "http://127.0.0.1:1234@elsewhere", "https://example.org"]:
            result = subprocess.run([OUTPUT, "mcp", "--origin", value], capture_output=True, input=b"", timeout=3)
            self.assertEqual((result.returncode, result.stdout), (2, b""))
        for size in ["1920x1920", "300x0", "0240x320", "600x480x1", "400X300", "device"]:
            result = subprocess.run([OUTPUT, "mcp", "--origin", "http://127.0.0.1:8000", "--viewport", size],
                                    capture_output=True, input=b"", timeout=3)
            self.assertEqual((result.returncode, result.stdout), (2, b""))

    def test_incomplete_messages_never_dispatch(self):
        with serve() as site:
            url, ledger = site.issue(None)
            request = {"jsonrpc": "2.0", "method": "tools/call", "id": 1, "params": {
                "_meta": META, "name": "flesh_step",
                "arguments": {"actions": [{"op": "goto", "url": url}]}}}
            encoded = json.dumps(request).encode()
            for malformed in (encoded, b"\xff" + encoded + b"\n", b" " * (2**20) + encoded + b"\n"):
                result = subprocess.run([OUTPUT, "mcp", "--origin", site.origin], input=malformed,
                                        env={"HOME": "", "PATH": ""},
                                        capture_output=True, timeout=5)
                self.assertEqual((result.returncode, result.stdout), (1, b""))
            self.assertEqual(ledger["visits"], 0)

    def test_protocol_and_identity(self):
        with serve() as site, instance(site.origin, "protocol") as (c, _):
            site.page = PAGE
            inspect = dict(name="flesh_step", arguments={})
            c.request("tools/list", error=-32600)
            c.request("unknown", notify=True)
            c.request("ping")
            c.request("tools/list", {"_meta": {**META, "io.modelcontextprotocol/protocolVersion": "unknown"}}, error=-32022)
            discovered, _ = c.request("server/discover", modern=True)
            self.assertIn("2026-07-28", discovered["supportedVersions"])
            self.assertEqual(discovered["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "flesh")
            c.request("ping", modern=True)
            c.request("tools/list", modern=True)
            self.assertTrue(c.send([], "full", modern=True)["ok"])
            c.initialize()
            c.request("unknown", error=-32601)
            c.request("tools/call", {"name": "other"}, error=-32602)
            c.proc.stdin.write(b"{bad json}\n")
            c.proc.stdin.flush()
            self.assertEqual(c.read()[0]["error"]["code"], -32700)
            duplicate = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"flesh_step","arguments":{"reset":false,"reset":true}}}\n'
            c.proc.stdin.write(duplicate)
            c.proc.stdin.flush()
            answer = c.read()[0]
            self.assertEqual((answer["id"], answer["error"]["code"]), (1, -32602))
            url, ledger = site.issue(None)
            go = {"op": "goto", "url": url}
            select = {"op": "click", "selector": "#select"}
            actions = [select, {"op": "unknown"}]
            for invalid in ({"actions": actions}, {"actions": [select] * 33}, {"unknown": 1},
                            {"actions": [{**select, "ref": "e1"}]}, {"observe": "raw"},
                            {"actions": [{**go, "url": "file:///"}]},
                            {"actions": [{**go, "url": site.origin + "@example.invalid/"}]},
                            {"actions": [{**go, "url": "http://127.0.0.1:1/"}]}):
                c.request("tools/call", {**inspect, "arguments": invalid}, error=-32602)
            original = c.send([go], "full", reset=True)
            key = button(apply(None, original["observation"]), "Select")[1]
            c.request("tools/call", {**inspect, "arguments": {"actions": [select]}}, notify=True)
            c.request("tools/call", {**inspect, "arguments": {"actions": actions, "reset": True}}, error=-32602)
            state = {"op": "expectText", "selector": "#state", "value": "Original"}
            self.assertTrue(c.send([state], "none")["ok"])
            self.assertFalse(c.send([{"op": "click", "selector": "button"}], "none")["ok"])
            self.assertFalse(c.send([{"op": "click", "selector": "#blocked"}], "none")["ok"])
            edit = {"op": "fill", "selector": "#field", "value": "São Paulo"}
            receipt = c.send([edit, {"op": "click", "ref": key}, {**state, "value": edit["value"]}], "delta")
            self.assertTrue(receipt["ok"], receipt)
            self.assertEqual(receipt["observation"]["kind"], "full")
            other, _ = site.issue(None)
            fresh = c.send([{**go, "url": other}], "full", reset=True)
            self.assertNotEqual(button(apply(None, fresh["observation"]), "Select")[1], key)
            stale = c.send([{"op": "click", "ref": key}], "none")
            self.assertEqual((stale["ok"], stale["completed"], stale["error"]), (False, 0, "stale reference"))
            self.assertEqual(ledger["submitted"], [])
            self.assertEqual(process_sample(c.proc)["children"], 0)


if __name__ == "__main__":
    unittest.main()
