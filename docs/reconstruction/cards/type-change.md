# Material and property type changes

The native card editor can prepare a replacement for every registered MAT or
PROP type in the same family and declared version. It presents retained,
removed, and new inputs before applying. Native ID and title are preserved;
the optional UNIT reference, including its absence, is preserved when the target
format supports it. Any unavoidable UNIT loss is explicit in the review.
The commit preserves card placement and following attachments, checks the
captured source/revision, and is one Undo operation.

Automatic retention requires an independently established physical input
quantity. Matching spelling, units, array position, or element class is not
enough. Repeated or nested data require new target-specific input. Unknown
quantity pairs remain available with an explicit removed/new-field preview.
No input is silently copied merely because it fits the new card's columns.

Changing a constitutive law changes its behavior. Retaining selected inputs
does not establish equal material response, MAT/PROP/element compatibility,
complete inputs, or acceptance by a solver. The user must inspect every removal,
new field, and reference before analysis.

## Public basis

The implementation uses independently authored quantity rules derived from
OpenCourant reader and native format facts at commit
`b86362f3e70a24fd6bc0d7b0cfdfaf8dd810d592`. The accompanying
[source manifest](type-change-public-sources.json) contains 32 public file URLs,
Git blob IDs, SHA-256 values, and lengths. No source body or upstream transfer
database is bundled.

| Input group | Established transfer boundary |
| --- | --- |
| Density | Initial and reference density remain separate quantities. A reference field is mapped only where the reader actually consumes it. LAW43 does not read a separate reference-density input. Conditional phase-specific LAW51 density is not inferred. |
| Isotropic elasticity | Young modulus and Poisson ratio map where they are independent reader inputs. LAW6 `nu` means viscosity. LAW38 has separate tensile/compressive Poisson inputs; LAW42 has no independent Young-modulus input and changes zero Poisson input to 0.495. |
| Johnson–Cook inputs | Yield, hardening, strain-rate, and thermal quantities map only where established. LAW2's alternate UTS/engineering-strain inputs are not hardening coefficients. Explicit zero is checked against different solver defaults. |
| Rate filtering | Frequency and enable flags are distinct inputs. Zero defaults differ between laws, and LAW2's plastic-rate branch changes zero-frequency behavior. |
| Shell properties | Inspected thickness, formulation, integration, hourglass/damping, direction, and update inputs map within the shell family. A TYPE11 target never receives a layer count automatically from another property's integration count. Layer material/position records are removed explicitly. |
| Solid and beam properties | Only inspected shared numerical inputs map. Same-position fields with different meanings, different section definitions, and cross-family element inputs do not automatically transfer. |
| Truss aliases | Registered TYPE2 and TRUS spellings dispatch to the same public reader, so area and initial gap transfer in both directions. |

The currently established material rules cover LAW0/1/2/4/6/27/36/38/42/43/44/66/70.
The inspected property pairs cover TYPE0/1/9/11, TYPE14/20, TYPE3/18, and TYPE2/TRUS.
Other registered types remain selectable with explicit unmapped quantities.
These lists describe automatic quantity rules, not a restriction on selectable
types or a claim that every field of a listed law is interchangeable.

## Bounded original observations

[Sanitized own-input observations](../../../tests/reconstruction/cards/fixtures/type-change-observations.json)
contain 13 focused cases and a traversal of all 2,814 cross-type pairs across
49 MAT and 22 PROP types. The traversal supplies at most five nonconditional
real inputs per source, each with the value 0.25. It does not cover every input,
flag branch, repeated record, or numeric value.

Source-proof admission was supplied for these own inputs to isolate the
original transfer operation. The observations therefore establish planner
decisions, not original GUI admission behavior, original Windows execution,
whole-program parity, or solver response.

| Comparison of the bounded pair probe | Pairs |
| --- | ---: |
| Same retained-field decisions | 2,728 |
| LAW4 native-field bindings independently repaired | 24 |
| Publicly established reference-density inputs retained additionally | 60 |
| Public TYPE2/TRUS alias quantities retained additionally | 2 |
| Unclassified differences or unbuildable product fixtures | 0 |

The 86 differences are deliberate and recorded per pair. In particular, the
observed original LAW4 behavior refers to unresolved pseudo-field destinations;
the implementation targets the real native fields. It does not reproduce that
metadata defect. The original table also omits some reference-density inputs
that the public readers demonstrably consume.

Additional regressions distinguish explicit zero from blank input, inspect
conditional yield/filter behavior, retain native comments and line endings,
report unmodeled source data, prevent silent title truncation, reject changes
to identity/units through automatic-transfer overrides, and exercise real Qt
preview/apply, placement, Undo/Redo, stale-input rejection, and save/reopen.

```sh
PYTHONPATH=src python -m pytest tests/reconstruction/cards/test_type_change.py
```

No solver execution is part of these transfer tests. Public-format validation
and an editable preview are not substitutes for a solver run.
