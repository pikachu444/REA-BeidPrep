# CAD face filters and selection clipboard

In **CAD bodies and geometry → Selection**, select exact, zero-based face IDs
in the displayed body. A click selects a face; Ctrl toggles, Shift adds and Alt
removes. Rectangle, circle and lasso regions select faces touched by the
displayed triangles through depth. Hidden bodies cannot be region-selected.
Changing the exact archived BREP clears the face selection. Native model
selection, cards and Undo history are unchanged by these controls.

**Washer Faces** measures the archived BREP in the isolated OCCT worker. The
default ring-area / hole-area ceiling is 4; it can also be set to values such
as 12–20. Surface area comes from OCCT surface integration. The nearest wire
distance is computed on the exact boundary. Eight samples per edge estimate
the farthest radius. These radii are measured about the line centroid, with
the analytic centre used for a full circle or ellipse. Generic line centroids
use OCCT's line-property integration. The default diameter interval is 2–30
in the archived body's coordinate unit, and minimum radial circularity is
0.3. Hole area is estimated as pi times the two radii. This descriptor is not
a largest-inscribed-circle computation.

Each inner boundary must satisfy the area criterion independently. The
original multi-hole exemption and exact generic-curve numerical behavior
have not been verified. Original Windows GUI execution and performance
equivalence are also unverified. Empty results preserve the selection. A
selection, filter, geometry or document change during inspection prevents
the result from replacing the current selection.

**Meshed / Unmeshed** default to verified adopted element-to-face ancestry.
The mesh state source control separately selects a current face-tagged
analysis-mesh preview. PART existence alone is insufficient.
Adopted faces with some surviving original elements count as partially
meshed, and the panel reports that condition. Unknown ancestry prevents
filtering without changing the selection. Preview classification is labelled
separately from adopted elements. An ancestry state where all original
elements survive does not certify geometric area coverage.

**View → Save selection to clipboard** writes native text for the current
selection. Face segments take priority over elements, then nodes, then
parts. Numeric IDs are sorted and deduplicated; segment node order, repeated
fourth nodes and explicit zero fourth fields are preserved. Equal IDs from
different source identities cannot be flattened silently. Empty selections
do not overwrite the clipboard. The export changes no model data.

Node lists use `/GRNOD/NODE/1`. Actual OpenCourant Starter testing rejected
the legacy `/GRNOD/1` form with two input-format errors. The canonical node
form, `/GRPART/1`, and `/SURF/SEG/1` all parsed with zero errors on authored
inputs. New group/surface IDs are placeholders, so pasting into an existing
deck requires choosing an unused identity. Element selections are plain
comment-prefixed ID lists rather than a new solver group card.

Reproducible checks: `tests/reconstruction/cad/test_face_selection.py`,
`tests/reconstruction/test_selection_clipboard.py`, and
`tests/reconstruction/test_selection_clipboard_starter.py`. The latter
accepts `CAELAB_OPENCOURANT_ROOT` and skips when a public solver runtime is
unavailable. The CAD checks accept `CAELAB_CAD_PYTHON` for an OCCT runtime.
