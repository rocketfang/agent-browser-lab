# Citation integrity

Can a viewer show the right page number while painting the wrong source?
These two opt-in studies use fictional harbour records. Each scorer compares
navigation metadata with marks printed inside the image itself. The checks
use synthetic pixel samples. They provide no browser performance or parity result.

## Reproduce offline

From this directory, use Python 3.11 or newer. No installation, browser,
server, network, saved captures or build is required.

```sh
python3 -B -S checks.py
python3 -B -S spread_checks.py
```

| Study | Correct observations | Contradictions detected | Inconclusive controls |
| --- | ---: | ---: | ---: |
| Search and history | 7/7 | 7/7 | 3/3 |
| Two folios on one canvas | 4/4 | 7/7 | 4/4 |

The generators also emit portable examples of each input format.

```sh
python3 -B -S checks.py --sample | python3 -B -S audit.py
python3 -B -S spread_checks.py --sample | python3 -B -S spread.py
```

The scorers read JSON from standard input only. Exit 0 requires every
checkpoint to pass, 1 indicates a contradiction or insufficient evidence,
and 2 indicates invalid input structure. Duplicate JSON fields are invalid.
The generators draw sparse color patches on gray in memory. They never
render the HTML. No automatic job runs this experiment.

## Search and history

[The archive](index.html) updates its heading before replacing the scan.
Open issue B from page 2 of the Tides results. Advance to scan 13, go back
twice, then forward twice. Expect results, B12, B13, B12, results, B12, B13.
Use the same tab and document. A fresh navigation would bypass history.

Record the real fragment, history state key, visible heading and topic
(null outside results), and the root element's session token, sequence and
popstate count. The scorer checks the printed accession strip and tide chart
separately. A stale B12 image, issue A under a B13 heading or a stale chart
with a current strip must fail. Results must restore the original filter.

## Two folios on one canvas

[The ledger](spread.html) keeps one manifest, canvas and image ID throughout.
Use the [IIIF canvas](https://iiif.io/api/presentation/3.0/#53-canvas) and
[pixel region](https://www.w3.org/TR/media-frags/#naming-space) as citation
coordinates. A viewer ordinal or temporary query parameter cannot identify
the entry. All identifiers are inert fictional strings.

| Step | Canvas x, y, width, height | Required ink | CSS viewport | Device scale |
| --- | --- | --- | --- | ---: |
| Full spread | 0, 0, 1600, 800 | 42v/116 left, 43r/117 right | 960 × 600 | 1 |
| Zoom | 80, 240, 640, 320 | 42v/116 | 960 × 600 | 1 |
| Pan | 880, 240, 640, 320 | 43r/117 | 960 × 600 | 1 |
| Scale | 880, 240, 640, 320 | 43r/117 | 768 × 480 | 1.25 |

Record the root element's manifest, canvas, image and target attributes
from its dataset, the SVG viewBox, its actual CSS bounding rectangle,
viewport dimensions and device pixel ratio. The centered 640 × 320 CSS
frame moves from (160, 140) to (80, 100) in device pixels. The scorer
independently tries both scales and both extents. Four corner marks locate
each visible leaf. Separate strips encode its folio and entry.

## Evidence limits

For future engine evidence, set `kind` to `capture`. Wait for the requested
state and `data-ready="yes"` within a bounded timeout. Capture a full 960 × 600
device-pixel viewport and confirm the metadata stayed stable across the
capture. Supply base64 PNG bytes in `png` (8-bit RGB or RGBA, non-interlaced).
Record unsupported actions explicitly and omit unstable observations.
Keep the browser version, input method and run ID with the original evidence.

A pass establishes consistency of the supplied samples only. The scorer
does not authenticate their origin or check unsampled text, OCR, arbitrary
zooms or every pixel. Updating a fixture requires reviewing the independent
expected values and running the negative controls again.
