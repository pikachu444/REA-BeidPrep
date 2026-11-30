# Fibre tutorial: actual model and remaining difference

The full public Tutorial 12 model now passes through calibration, orientation mapping, saved-project reopen, native Qt review, separate Starter/Engine export and an actual 20 ms OpenCourant solve. The result is **not equivalent to the published reference after failure**. The exact input hashes and numerical comparison are in `fibre-tutorial-validation.json`.

The input is the PA6 GF50 two-gate moulded plate and a tensile specimen cut from it: 58,057 source nodes, 317,948 source tetrahedra and 6,080 target Hex8 elements. All 6,080 elements receive a direct orientation sample after identifying 1,296 machined faces. Every one of the 54,720 tensor components agrees with the original at its float32 reading precision. The independent binary64 calculation differs by at most 2.98e-8. No elements were removed or neighbour-filled to obtain that comparison.

The exported model has 69 material groups, matching the public reference count. Grouping uses the first two orientation eigenvalues; stiffness matrices and Hill quadratic forms are averaged before recovering material constants. Each group's hardening scale averages element E1/master E. The native hardening table preserves the measured elastic knee and increasing plastic-strain samples separately from the invertible law used by the internal secant solver. Maximum relative differences across native LAW93 fields are 2.13e-5; FAIL fields still differ by up to 29.38% because the default reference specimen profile has not been obtained. A fitted profile is explicitly identified when no measured profile is supplied.

| Quantity | Published reference | Independent run | Difference |
|---|---:|---:|---:|
| Chord modulus, 0.05–0.25% strain | 11,086.296 MPa | 11,086.266 MPa | −0.000271% |
| Fixed-grip peak force | 3,064.715 N | 3,108.025 N | +1.413% |
| First 3 ms force-curve RMSE | — | 1,047.219 N | 34.170% of reference peak |
| Deleted Hex8 in first affected saved frame | 54 | 60 | Different failure pattern |

Both native listings report normal termination, exit 0, without warnings or a user stop. The single-thread run took 273.6 s and the solver peak RSS was 175.6 MiB. The first affected saved frame is near 2.000 ms and the preceding intact frame is near 1.667 ms; these observations bound the deletion onset but do not locate its exact time. Forces are obtained by differentiating the native rigid-body impulse, without smoothing, and the strain uses the same 50 mm extensometer nodes and 40 mm² initial area. The reference history is a **software result**, not a physical measurement of this tensile bar. Similar stiffness and peak force do not erase the post-failure mismatch.

The actual Qt window reopened the 14.3 MB project with its PAT/XML/weld sources, displayed all 6,080 mapping rows including the final native EID, rendered the fibre field, saved one Undo/Redo operation and exported all elements into 69 groups. A reproduction-driver export produced exactly the four native input files used by the completed solve. Later independent review corrected two real workflows: explicit isotropic/weak specimen profiles now retain all three supplied orientation eigenvalues, and existing NODE/RBODY time histories are preserved byte-for-byte through fibre PART splitting. These observations use Linux Qt/VTK; original Windows application equivalence and large-model performance remain open.

## Reproduce with files you provide

Download the tutorial inputs from [the publisher](https://beidersim.com/download/tutorials). The reference results are distributed in [the corresponding result archive](https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_tutorial_results_2.0b.zip). Vendor model files, supplier data and built-in profiles are not bundled in this repository.

Save the calibrated material through the native material library, then select its JSON entry. The command recalibrates the declared request, keeps the input files unchanged and requires a new output folder:

```bash
python scripts/reconstruction/validate_fibre_tutorial.py \
  --tutorial-dir /path/to/12_Fibre_module \
  --material /path/to/material-library-entry.json \
  --source-unit m \
  --output /path/to/new-comparison \
  --solver-root /path/to/OpenCourant \
  --reference-history /path/to/test_bar_fibreT01
```

Omit `--solver-root` and `--reference-history` for calibration, mapping, project and native export only. A supplied solver is inspected for the host platform before execution. Windows execution, the separate one-gate/six-bar demonstration, unavailable default profiles and physical experimental validation still require their own completed comparisons; this tutorial does not close those requirements.
