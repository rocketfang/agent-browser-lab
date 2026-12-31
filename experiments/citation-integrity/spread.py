"""Passive check of a whole canvas and two folio regions. Reads stdin only."""
import zlib
from audit import decode, score_input, INK, PAPER, TEAL, RUST

BASE = "https://tideworks.invalid/"
IDS = dict(manifest=BASE+"manifest/ledger-vii", canvas=BASE+"canvas/gull",
           image=BASE+"image/gull")
# Independent transcription. Canvas coordinates use the upper left origin.
FULL = [0, 0, 1600, 800]
LEFT = [80, 240, 640, 320]
RIGHT = [880, 240, 640, 320]
L, R = "42v/116", "43r/117"
# CSS viewport width, height, device pixels per CSS pixel. Both produce 960x600.
SCREENS = ((960, 600, 1), (768, 480, 1.25))
EXPECTED = {
    "full":  (FULL, 0, (L, R)),
    "zoom":  (LEFT, 0, (L,)),
    "pan":   (RIGHT, 0, (R,)),
    "scale": (RIGHT, 1, (R,)),
}


def leaf(patch, ox, oy, scale):
    def sample(x, y, color):
        return patch(round(ox + x*scale), round(oy + y*scale), color)

    # Do not read codes from a region without four visible registration marks.
    if not all(sample(x, y, rgb) for x, y, rgb in [
        (20, 20, TEAL), (620, 20, RUST), (20, 300, RUST), (620, 300, TEAL)
    ]):
        return None

    def strip(y):
        value = 0
        for x in range(284, 565, 40):
            dark = sample(x, y, INK)
            if not dark and not sample(x, y, PAPER):
                return None
            value = 2*value + int(dark)
        return value

    folio = {0x96: "42v", 0x69: "43r"}.get(strip(68))
    entry = {0x3C: "116", 0xC3: "117"}.get(strip(252))
    return folio+"/"+entry if folio and entry else None


def painted(png):
    patch = decode(png)
    matches = []
    # Try both scales and full/zoom independently of the viewer's claims.
    for screen, (w, h, ratio) in enumerate(SCREENS):
        x, y = (w-640)/2, (h-320)/2
        # In a zoomed frame either leaf fills the aperture. Infer which one
        # from its ink, independently of the reported canvas fragment.
        for width, origins in ((FULL[2], (LEFT, RIGHT)), (LEFT[2], ((0, 0),))):
            factor = 640 / width
            plates = tuple(
                leaf(patch, (x + cx*factor)*ratio, (y + cy*factor)*ratio, factor*ratio)
                for cx, cy, *_ in origins
            )
            if all(plates):
                matches.append((screen, plates))
    return matches[0] if len(matches) == 1 else None


def assess(bundle):
    if not isinstance(bundle, dict) or bundle.get("kind") not in ("synthetic", "capture"):
        raise ValueError("missing provenance class")
    steps = bundle.get("steps")
    if not isinstance(steps, dict) or set(steps)-set(EXPECTED):
        raise ValueError("unknown steps")
    details = {}
    session = None
    for name, (rect, screen, plates) in EXPECTED.items():
        row = steps.get(name)
        if not isinstance(row, dict) or row.get("unsupported") is True:
            details[name] = dict(verdict="inconclusive", missing=["observation"])
            continue
        w, h, ratio = SCREENS[screen]
        want = dict(IDS, target=IDS["canvas"]+"#xywh=pixel:"+",".join(map(str, rect)),
                    viewport=[w,h], dpr=ratio, frame=[(w-640)//2,(h-320)//2,640,320],
                    viewBox=rect)
        missing = [k for k in want if row.get(k) is None]
        if "dpr" not in missing and type(row["dpr"]) not in (int, float):
            missing.append("dpr")
        wrong = [k for k, v in want.items() if k not in missing and row[k] != v]
        if row.get("ready") is not True:
            missing.append("settled view")
        token = row.get("session")
        if not token or not isinstance(token, str):
            missing.append("document token")
        elif session is None:
            session = token
        elif session != token:
            wrong.append("document changed")
        try:
            observed = painted(row.get("png"))
        except (ValueError, TypeError, zlib.error):
            observed = None
        if observed is None:
            missing.append("unique visible region")
        else:
            scale, actual = observed
            if scale != screen:
                wrong.append("paint scale")
            if actual != plates:
                wrong.append("painted folio/entry or extent")
        verdict = "fail" if wrong else "inconclusive" if missing else "pass"
        details[name] = dict(verdict=verdict, wrong=wrong, missing=missing,
                             observed=observed[1] if observed else None)
    outcomes = [v["verdict"] for v in details.values()]
    verdict = "fail" if "fail" in outcomes else "inconclusive" if "inconclusive" in outcomes else "pass"
    return dict(kind=bundle["kind"], verdict=verdict, passed=outcomes.count("pass"),
                steps=details, provenance="Caller supplied, engine execution unverified")


if __name__ == "__main__":
    score_input(assess, 16_100_000)
