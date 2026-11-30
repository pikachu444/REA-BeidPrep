# Two-point distance measurement

Choose **View → Measure distance…**. The selection bar switches to **Point
(measure)**. Click two visible model vertices, then choose **Compute**. The
panel and main status bar show the straight-line distance in millimetres. The
orange markers and line are display overlays; measurement does not edit the
mesh, CAD geometry, selection, native cards, or Undo history.

In **CAD bodies and geometry**, choose the **Selection** tab and **Measure
distance…** to use the same tool on the currently displayed CAD body. Point
picks use displayed CAD tessellation vertices. Turning off measurement point
mode restores the CAD face/edge picking controls.

**Clear Picks** removes the two points and result so another pair can be picked.
Turn off **Point — click two model points** to return to ordinary view picking.
Closing the panel restores the previous pick mode. A source edit, document
change, or CAD body/display change clears stale picks. Other active tools that
claim the same viewport must be disabled before picking; a different viewport
has an independent claim.

Native model coordinates use the declared input length unit, independently of
the solver working-unit row. CAD coordinates use the selected body's declared
metadata unit. If a supported coordinate unit is not declared, select it
explicitly in the panel. Changing this choice clears existing picks. Results
always use mm. Unknown units and nonfinite or unrepresentable distances produce
an explicit diagnostic.

Implementation: `reconstruction/measurement.py` supplies independent numeric
conversion and scaled Euclidean distance; `ui/reconstruction_measurement.py`
shares the native point-picking panel between model and CAD views;
`ui/viewport_gestures.py` coordinates viewport gesture ownership.

The workflow follows the published R3.10 controls. Independent Linux Qt/VTK
regressions exercise actual model clicks, 3–4–5 distances, input units mm/cm/m,
CAD metadata units, status display, clear, stale edits, gesture conflicts, and
close/reopen/host shutdown. Numerical checks cover the supported units and
extreme finite magnitudes. These are not a Windows execution comparison or a
claim that the original application's private implementation was recovered.
