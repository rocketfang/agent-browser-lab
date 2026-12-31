"""Portable test vectors only. No page rendering or browser interaction."""
from checks import encode_viewport, run_checks
from spread import assess


def witness(plates, scaled=False, clipped=False):
    # Independent device-space coordinates, not taken from the viewer or scorer.
    stride = 2881
    raw = bytearray((b"\x00"+b"\xd2"*2880)*600)
    if len(plates) == 2:
        origins, factor = [(192,236), (512,236)], 0.4
    elif scaled:
        origins, factor = [(80,100)], 1.25
    else:
        origins, factor = [(160,140)], 1
    for (ox,oy), (folio,entry) in zip(origins,plates):
        def dot(x,y,color):
            cx, cy = round(ox+factor*x), round(oy+factor*y)
            for j in range(cy-3,cy+4):
                offset = stride*j + 1 + 3*(cx-3)
                raw[offset:offset+21] = bytes.fromhex(color)*7
        dot(20,20,"167568")
        dot(620,20,"a74727")
        dot(20,300,"a74727")
        if not clipped:
            dot(620,300,"167568")
        bars = [(68, {0,3,5,6} if folio == "42v" else {1,2,4,7}),
                (252, {2,3,4,5} if entry == 116 else {0,1,6,7})]
        for y, dark in bars:
            for i in range(8):
                dot(284+40*i, y, "193740" if i in dark else "f6efdc")
    return encode_viewport(raw)


A, B = ("42v",116), ("43r",117)


def sample():
    steps = {}
    for name, rect, plates in [
        ("full",[0,0,1600,800],[A,B]), ("zoom",[80,240,640,320],[A]),
        ("pan",[880,240,640,320],[B]), ("scale",[880,240,640,320],[B]),
    ]:
        canvas = "https://tideworks.invalid/canvas/gull"
        scaled = name=="scale"
        steps[name] = dict(
            session="fictional-spread", ready=True, canvas=canvas,
            manifest="https://tideworks.invalid/manifest/ledger-vii",
            image="https://tideworks.invalid/image/gull",
            target=canvas+"#xywh=pixel:"+",".join(map(str,rect)), viewBox=rect,
            viewport=[768,480] if scaled else [960,600], dpr=1.25 if scaled else 1,
            frame=[64,80,640,320] if scaled else [160,140,640,320],
            png=witness(plates,scaled),
        )
    return dict(kind="synthetic",steps=steps)


def verify(clean):
    steps = clean["steps"]
    test = assess(clean)
    assert test["verdict"] == "pass" and test["passed"] == 4
    print("complete control 4/4")
    for label, name, edit, outcome, reason in [
        ("stale zoom","zoom",dict(png=steps["full"]["png"]),"fail","painted folio"),
        ("stale pan","pan",dict(png=steps["zoom"]["png"]),"fail","painted folio"),
        ("stale scale","scale",dict(png=steps["pan"]["png"]),"fail","paint scale"),
        ("swapped leaves","full",dict(png=witness([B,A])),"fail","painted folio"),
        ("right label, wrong entry","pan",dict(png=witness([("43r",116)])),"fail","painted folio"),
        ("CSS rect as canvas region","pan",dict(target=steps["pan"]["canvas"]+"#xywh=pixel:160,140,640,320"),"fail","target"),
        ("old viewBox","pan",dict(viewBox=steps["zoom"]["viewBox"]),"fail","viewBox"),
        ("clipped entry","pan",dict(png=witness([B],clipped=True)),"inconclusive","unique visible"),
        ("no screenshot","zoom",dict(png=None),"inconclusive","unique visible"),
        ("unknown scale","scale",dict(dpr=None),"inconclusive","dpr"),
        ("no full observation","full",None,"inconclusive","observation"),
    ]:
        altered = steps.copy()
        if edit is None:
            del altered[name]
        else:
            altered[name] = dict(steps[name], **edit)
        report = assess(dict(clean, steps=altered))
        row = report["steps"][name]
        assert report["verdict"] == outcome and report["passed"] == 3, label
        assert reason in " ".join(row.get("wrong",[]) + row.get("missing",[])), label
        print(label, outcome, row.get("observed"))
    noisy = {k:dict(v,ordinal=999,query="?page=42v") for k,v in steps.items()}
    assert assess(dict(clean, steps=noisy))["verdict"]=="pass"
    print("irrelevant ordinal/query ignored")


if __name__ == "__main__":
    run_checks(sample, verify)
