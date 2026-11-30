# Material attachment evidence

The attachment workflow has two separate kinds of executable evidence.

## Isolated original-function observations

`tests/reconstruction/cards/fixtures/material_attachment_oracle.json` contains
26 authored-input observations: 12 blank-card builds, six identity cases,
three availability cases and five placement cases. The original recovered
`material_attach`, `card_placement`, `deck_files` and `radedit_core` code
objects ran under Linux CPython 3.10. Instruction bytes were unchanged;
unpacker entry/exit instrumentation constants were replaced by no-op
callables. The fixture records code hashes, metadata hash and scope.

The harness supplied a data-only project/window, admitted the chosen
templates through the widget availability gate, and supplied an explicit
2026 deck version. These observations do not prove the original GUI's
availability policy, licence state or Windows behavior. Original source,
bytecode, templates and executable harness remain outside this repository.

The observed contracts are:

- Copy the material's native ID; do not substitute a row index or inherit its
  unit ID. All body fields remain blank until explicitly edited.
- Permit multiple failure cards, including repeated types. Refuse a second
  EOS for the same material after admission.
- Place cards after a main-file material and its contiguous attachments.
  Included and protected initial-state materials receive attachments in the
  main file without rewriting the include.
- If a material lies after `/END`, preserve it there but place the new card
  before `/END`, with a warning that the material itself is inactive.

The product's 26 comparison tests pass. One explicit difference is retained:
the original isolated identity helper returns zero for a zero suffix, while
the product refuses to create attachments for a nonpositive native ID.

## Public Starter readback

`material-attachment-solver-readback.json` records eight executed cases and
the precise input, executable and output hashes. The public fixture is the
pinned 12-node, two-brick `column_0000.rad`; only copies are modified. Authored
inputs use `/BEGIN 2019`, LAW3 and material ID 71. The public OpenCourant
Starter identifies commit `cb760c206e346eff12161a2268b134ef9d48a4ef`.

| Case | Observed result |
| --- | --- |
| Baseline | Normal termination, material 71 |
| Two BIQUAD failures | Both echoed for the material; C3 values 0.33 and 0.44 |
| One linear EOS | Material ID 71, initial pressure 0.012, bulk modulus 175 |
| Failure and EOS | Both read without errors or warnings |
| Included material | Main-file attachments read; include hash unchanged |
| Failure references absent material 72 | Warning 3050; failure not retained |
| EOS references absent material 72 | Error 1663; exit 2 |
| Deliberate duplicate EOS raw input | Both echoed without diagnostics; product adapter refuses this input |

The duplicate-EOS control establishes that Starter acceptance alone is not
a duplicate guard. This run does not measure which duplicate governs the
subsequent constitutive response. No Engine fracture response, EOS physical
equivalence, all-45-type compatibility or all-version coverage is claimed.
The schema's 2017 LINEAR entry does not expose the same numeric row as 2019;
this evidence uses 2019 explicitly.

Reproduce with:

```sh
PYTHONPATH=src python tests/reconstruction/cards/run_material_attachment_solver.py \
  --solver-root /path/to/OpenCourant \
  --fixtures /path/to/public-result-fixtures \
  --output /path/to/own-attachment-validation
```

The script asserts every numeric readback and expected negative-control
diagnostic. Format references are the official
[/FAIL/BIQUAD](https://2024.help.altair.com/2024.1/hwsolvers/rad/topics/solvers/rad/fail_biquad_starter_r.htm)
and [/EOS/LINEAR](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/eos_linear_starter_r.htm)
pages. They describe the fields; the executed readback supplies the evidence
for these particular generated inputs.
