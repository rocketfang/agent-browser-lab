"""Local input regressions for clipping, nested scrollports and recycled records."""
import unittest

from client import instance
from fixture import serve, strict_json
from verify import apply, button


def page(*, x=20, y=720, nested=False, field=False, on_scroll="", shield=False):
    """The page only records effects. The driver has to expose and hit the control."""
    target = ('<input id="pick" data-row="7" aria-label="Count" value="0">' if field else
              '<button id="pick" data-row="7"><span>Adjust</span></button>')
    panel = f"""<div id="panel"><div id="track">{target}</div></div>"""
    if nested:
        panel = f"""<div style="height:850px"></div>
                    <div id="outer"><div id="lane">{panel}</div></div>"""
    cover = '<button id="cover">Cover</button>' if shield else ''
    return f"""<!doctype html><meta charset="utf-8"><title>Assignments</title>
    <style>
    body {{margin:0}}
    #outer {{width:330px;height:240px;overflow:auto}}
    #lane {{position:relative;width:1200px;height:1200px}}
    #lane #panel {{position:absolute;left:720px;top:800px}}
    #panel {{width:260px;height:130px;overflow:auto}}
    #track {{position:relative;width:1400px;height:1300px}}
    #pick {{position:absolute;left:{x}px;top:{y}px;width:108px;height:32px}}
    #cover {{position:fixed;left:0;top:0;width:270px;height:140px;z-index:10}}
    #tail {{display:block}}
    </style>
    {panel}{cover}<button id="tail">Other row</button>
    <div hidden><output id="status">idle</output><output id="effects"></output>
    <output id="scroll">no</output><output id="position"></output></div>
    <script>
    const get = id => document.getElementById(id);
    const panel = get("panel"), outer = get("outer"), pick = get("pick");
    const effects = get("effects"), statusNode = get("status");
    const mark = event => effects.textContent += event.type + " ";
    for (const name of ["mousedown","input","keydown","click"])
        document.addEventListener(name, mark, true);
    panel.addEventListener("scroll", () => {{
        if (get("scroll").textContent !== "no") return;
        get("scroll").textContent = "yes";
        {on_scroll}
    }});
    function record() {{
        const b = pick.getBoundingClientRect();
        const hit = document.elementFromPoint(b.left + b.width/2, b.top + b.height/2);
        get("position").textContent = JSON.stringify([panel.scrollLeft, panel.scrollTop,
            outer ? outer.scrollLeft : 0, outer ? outer.scrollTop : 0, window.scrollY, pick.contains(hit)]);
    }}
    pick.addEventListener("mouseover", () => {{ record(); statusNode.textContent = "hover"; }});
    pick.addEventListener("input", () => {{ record(); statusNode.textContent = pick.value; }});
    document.addEventListener("click", event => {{
        record();
        const value = (pick.contains(event.target) && event.isTrusted) ? pick.dataset.row : "wrong";
        fetch("write", {{method:"POST",body:value}}).then(() => statusNode.textContent = "saved");
    }});
    </script>""".encode()


class ScrollTests(unittest.TestCase):
    def setUp(self):
        self.site = self.enterContext(serve())
        self.client, _ = self.enterContext(instance(self.site.origin, "scroll", "640x480"))
        self.client.initialize()

    def open(self, **options):
        self.site.page = page(**options)
        url, self.log = self.site.issue(None)
        receipt = self.client.send([dict(op="goto", url=url)], "full", reset=True,
                                   operation_id=self.log["caseId"] + "-open")
        self.assertTrue(receipt["ok"], receipt)
        return button(apply(None, receipt["observation"]), "Adjust")[1] if not options.get("field") else None

    def send(self, actions):
        return self.client.send(actions, "none", operation_id=self.log["caseId"] + "-input")

    def position(self):
        offsets = strict_json(self.client.texts(["#position"])[0][0])
        self.assertIs(offsets[-1], True, offsets)
        return offsets[:-1]

    def commit(self, **step):
        receipt = self.send([dict(op="click", **step), dict(op="expectText", selector="#status", value="saved")])
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual((self.log["submitted"], self.log["writes"]), (["7"], ["7"]))
        self.assertEqual(self.client.texts(["#effects"])[0][0].split(), ["mousedown", "click"])
        return self.position()

    def test_clipped_inside_viewport(self):
        # The center is inside the screen but below the 130px scrollport.
        self.open(y=220)
        x, y, *rest = self.commit(selector="#pick")
        self.assertGreater(y, 0)
        self.assertEqual([x, *rest], [0, 0, 0, 0])

    def test_horizontal_only(self):
        self.open(x=910, y=16)
        x, *rest = self.commit(role="button", name="Adjust")
        self.assertGreater(x, 0)
        self.assertEqual(rest, [0, 0, 0, 0])

    def test_both_axes_inside_two_panels_and_document(self):
        key = self.open(x=940, nested=True)
        offsets = self.commit(ref=key)
        self.assertTrue(all(n > 0 for n in offsets), offsets)

    def test_already_visible_stays_put(self):
        self.open(y=32)
        self.assertEqual(self.commit(selector="#pick"), [0] * 5)
        self.assertEqual(self.client.texts(["#scroll"])[0], ["no"])

    def test_geometry_changes_after_scroll(self):
        self.open(on_scroll='pick.style.top = "1010px";')
        _, y, *_ = self.commit(selector='[data-row="7"]')
        self.assertGreater(y, 880)

    def test_return_to_first_row(self):
        # First hover reaches the far corner. The next command must scroll
        # in the opposite direction without treating the old bounds as current.
        self.open(x=900, on_scroll='''
            const first = document.createElement("button");
            first.id = "first";
            first.textContent = "First";
            first.onmouseover = () => {
                get("status").textContent = panel.scrollLeft < 10 && panel.scrollTop < 10 ? "first" : "wrong";
            };
            get("track").appendChild(first);
        ''')
        receipt = self.send([dict(op="hover", selector="#pick"), dict(op="hover", selector="#first"),
                             dict(op="expectText", selector="#status", value="first")])
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual((self.log["submitted"], self.log["writes"]), ([], []))

    def test_input_paths(self):
        for op in ("hover", "fill", "press"):
            with self.subTest(op=op):
                self.open(field=op == "fill")
                action = dict(op=op, selector="#pick")
                if op != "hover":
                    action["value"] = "17" if op == "fill" else "Space"
                label = {"hover": "hover", "fill": "17", "press": "saved"}[op]
                receipt = self.send([action, dict(op="expectText", selector="#status", value=label)])
                self.assertTrue(receipt["ok"], receipt)
                self.assertGreater(self.position()[1], 0)
                self.assertEqual(self.log["writes"], ["7"] if op == "press" else [])
                self.assertEqual(self.log["submitted"], self.log["writes"])

    def refuse(self, action):
        receipt = self.send([action, dict(op="click", selector="#tail")])
        self.assertEqual((receipt["ok"], receipt["completed"], receipt.get("retrySafe")), (False, 0, False),
                         receipt)
        self.assertEqual(self.client.texts(["#scroll", "#effects"])[0], ["yes", ""])
        self.assertEqual((self.log["submitted"], self.log["writes"]), ([], []))

    def test_recycled_record(self):
        for op in ("click", "dblclick", "hover", "fill", "press", "keySequence"):
            with self.subTest(op=op):
                self.open(on_scroll='pick.dataset.row = "8";', field=op == "fill")
                action = dict(op=op, selector='[data-row="7"]')
                if op in ("fill", "press"):
                    action["value"] = "28" if op == "fill" else "Space"
                elif op == "keySequence":
                    action["events"] = [dict(type=t, key="Space") for t in ("down", "up")]
                self.refuse(action)

    def test_relabel_and_ambiguity(self):
        for change in ('pick.setAttribute("aria-label","Delete");',
                       'get("tail").textContent = "Adjust";'):
            with self.subTest(change=change):
                self.open(on_scroll=change)
                self.refuse(dict(op="click", role="button", name="Adjust"))

    def test_replacement_cannot_inherit_click(self):
        for locator in ("ref", "selector"):
            with self.subTest(locator=locator):
                key = self.open(on_scroll='pick.replaceWith(pick.cloneNode(true));')
                self.refuse(dict(op="click", **{locator: key if locator == "ref" else "#pick"}))
                new = self.client.send([], "full")
                self.assertNotEqual(button(apply(None, new["observation"]), "Adjust")[1], key)

    def test_occluded_or_disabled_after_scroll(self):
        for options in (dict(shield=True), dict(on_scroll="pick.disabled = true;")):
            with self.subTest(options=options):
                self.open(**options)
                self.refuse(dict(op="click", selector="#pick"))


if __name__ == "__main__":
    unittest.main()
