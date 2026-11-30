# Native elementwise thickness

`reconstruction.thickness.apply_shell_thickness` assigns physical reference
thickness to each generated `/SHELL` or `/SH3N` element's columns 81–100.
It preserves connectivity, native identities, orthotropy angle, comments and
line endings. Values are supplied explicitly in the model's length unit;
interpolation and unit conversion happen before the writer is called.

`thickness_cards` is a separate initial-state writer for `/INISHE/THICK` and
`/INISH3/THICK`. These cards change the starting shell thickness but preserve
reference mass. They are not used to represent a new CAD part's reference
thickness. The initial-state path rejects TYPE11/TYPE16 properties and aliases,
as required by the public keyword contract. Existing initial-state references
remain remeshing blockers rather than being silently rewritten.

Three actual public OpenCourant Starter/Engine runs used an independently
constructed patch containing two quads and two triangles. Their areas were
1, 1, 0.5 and 0.5 mm², density was 1 kg/mm³, and the shell property's thickness
was 1 mm. All three runs terminated normally.

| Input | Starter mass (kg) | A001 element thicknesses (mm) |
| --- | ---: | --- |
| Property only | 3.0 | 1, 1, 1, 1 |
| Initial-state thickness | 3.0 | 0.1, 0.2, 0.3, 0.4 |
| Physical element-row thickness | 0.65 | 0.1, 0.2, 0.3, 0.4 |

The physical mass agrees with the independent area × thickness × density sum.
The binary animation values were checked by native element ID within 2e-8,
accounting for float32 animation storage. This test uses an elastic TYPE1 shell
property; it does not establish composite/layer-property thickness scaling.

Inputs, binary hashes and numerical observations are recorded in
`tests/reconstruction/fixtures/thickness_solver_acceptance.json`. Reproduce
with a built public solver and the project's Python environment:

```sh
PYTHONPATH=src .venv/bin/python tests/reconstruction/run_thickness_solver.py --solver-root /absolute/OpenCourant --output /absolute/new/thickness-check
```

The native formats are documented by the public
[/SHELL](https://2025.help.altair.com/2025/hwsolvers/rad/topics/solvers/rad/shell_starter_r.htm),
[/SH3N](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/sh3n_starter_r.htm), and
[/INISHE/THICK](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/inishe_inish3_thick_starter_r.htm)
references. No recovered program bodies are included in the implementation.


The CAD worker supplies a field tied to the exact BREP hash and CAD length
unit. Its own variable curved-wall fixture has966 XYZ/UV samples, including264
boundary samples. Actual Netgen meshes at size2 cover every centre of1370
triangles or600 mapped quads. Interpolation is piecewise linear in the exact
CAD support parameters; it never fills uncovered regions by nearest value or
extrapolation. The source extraction's global coverage remains unverified.
Native Qt adoption and replacement preserve physical values after mm-to-m
conversion, and each operation is one Undo. Mixed constant/variable face
fields and periodic fitted fields are still open; missing face coverage blocks
adoption instead of silently reverting to nominal property thickness.
