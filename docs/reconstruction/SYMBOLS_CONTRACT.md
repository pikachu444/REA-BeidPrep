# Native model symbols

`CANDIDATE-012` now has a native endpoint: **View → Model symbols…**. The action is installed in `MainWindow` and all eight presentation profiles. It reads the current native document; visibility, colors and glyph controls never edit native cards, model selection or Undo history.

## Implemented contract

| Native family | Display and numerical meaning |
| --- | --- |
| `/BCS` | Translation cones, rotation stop arcs, all-fixed encastre, six-DOF code badge |
| `/CLOAD` | Force arrow or moment arc; signed first nonzero function ordinate multiplied by scale |
| `/IMPVEL` | Imposed velocity arrow or angular-velocity arc |
| `/IMPDISP` | Base-card displacement arrow or rotation arc |
| `/INIVEL/TRA` | Initial velocity direction and full vector magnitude |
| `/PLOAD` | Signed oriented segment normals, end-anchored arrows, surface outline |
| `/GRAV` | Camera-aligned inset, summed only for identical resolved node sets |
| `/RWALL/PLANE`, `/PARAL`, `/CYL`, `/SPHER` | Normal/axis arrows and physical wall wire geometry; moving-node center reads live coordinates |

For function-driven cards, stored ordinate order matters. The first nonzero ordinate determines sign and displayed magnitude; it is not the maximum or a current-time solver evaluation. A zero/blank scale has the observed original effective value of one. A zero function ID uses constant one. Mixed positive and negative ordinates produce the `±` badge. Missing or identically zero functions are explicit diagnostics.

Node groups support `/GRNOD/NODE`, `/GENE` inclusive first/last pairs, `/PART`, `/BOX` with axis-aligned `/BOX/RECTA`, and recursive `/GRNOD` union/minus groups. Negative nested groups remain subtracted even when re-added later in the list. Cycles and ambiguous group identities are refused. PART membership uses complete native records instead of the viewport's potentially partial element projection.

Explicit `/SURF/SEG` geometry does not require a selectable whole element. A triangular segment repeats its last node in the four-slot representation; its original display center is the mean of those four slots, not the triangle centroid. Positive normal is `(p2-p0) × (p3-p1)`. Other supported native surfaces use the existing checked `shell_targets.resolve_surface` as an independent extension. Missing/ambiguous nodes and degenerate segments are counted and exposed; invalid positions are never invented.

All cards start hidden. Show/hide, isolate, per-card colors, family filtering, labels and optional compact groups are available. Full mode uses VTK instancing without an entity-count cutoff. Compact mode retains every target dot and the complete target arrays. Glyph dimensions stay fixed in screen pixels; normal color respects depth and a second 30%-opacity layer reveals occluded symbols. Overlay actors are not pickable. Pressure outlines and finite wall dimensions remain in model coordinates; infinite plane/cylinder display extent is a visual proxy.

The controller refreshes after document revisions, including card/node edits and Undo/Redo, while preserving surviving `(family, native ID)` visibility/color entries. A different document resets those entries. Closing only the panel retains its overlay. Accepted host closure stops polling and removes renderers/observers before viewport finalization; queued callbacks and direct calls cannot render afterward. A rejected host close leaves the controller active.

## Evidence and limits

- **27 original own-input numerical fixtures** cover the reader and glyph placement for the eight families, group forms, sign changes, missing references, refusals and four wall shapes. The committed fixture contains only independently supplied inputs and numerical/semantic outputs. No original source, bytecode or keys are included.
- **63 symbols tests** pass, including actual native reads, no source mutation, pressure after node edit/Undo, duplicated-node handling, a 5,101-target full display, memory preflight refusal, all presentation profiles, actual Qt viewport integration, actual offscreen VTK depth occlusion, all glyph/wall shapes and gravity aggregation.
- RWALL axes and PARAL normals remain finite for `1e-200` and `1e200` coordinates; an unrepresentable coordinate difference is refused explicitly. Initial velocity normalization likewise handles finite tiny/large magnitudes.
- Together with the existing presentation-adapter suite, the focused command below reports **88 passed**.

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python -m pytest \
  tests/reconstruction/symbols tests/test_reference_adapters.py -q
```

This is not evidence of complete original Windows GUI or same-input throughput equivalence. Independent glyph geometry is not a pixel-for-pixel copy. All active BCS directions are displayed; the observed original glyph dictionary overwrote earlier axes of the same shape. The original sampled large-group display is replaced by full instancing or full-target compact dots, with actual memory-capacity checks and no arbitrary entity cap.

Nonzero local skew/frame directions, non-TRA initial velocity, non-base imposed displacement, unrecognized rigid-wall subtypes and unresolved per-card dimensional unit conversions remain explicit diagnostics. They are not silently rendered as global directions. Global magnitude units are reported only from declared units; unknown units stay unknown. The endpoint does not imply support for other card families merely because they exist in the registry.

Sources: `reconstruction/symbols/{core,session,geometry,render}.py`, `ui/reconstruction_symbols.py`; fixtures and tests: `tests/reconstruction/symbols/`.

The native overlay now explicitly releases its GPU resources once during an
accepted host close, before viewport finalization, then removes view props,
renderers, observers and Python VTK references. Shutdown after a recorded
finalization skips GPU release. Actual native Qt regressions cover repeated
close/deferred-delete/GC/new-window render and idempotent shutdown. This
hardening is not evidence that symbols caused an unrelated full-suite crash.
