# Fibre tutorial: actual model and remaining difference

The full public Tutorial 12 model now passes through calibration, orientation mapping, saved-project reopen, native Qt review, separate Starter/Engine export and an actual 20 ms OpenCourant solve. The result is **not equivalent to the published reference after failure**. The exact input hashes and numerical comparison are in `fibre-tutorial-validation.json`.

The input is the PA6 GF50 two-gate moulded plate and a tensile specimen cut from it: 58,057 source nodes, 317,948 source tetrahedra and 6,080 target Hex8 elements. All 6,080 elements receive a direct orientation sample after identifying 1,296 machined faces. Every one of the 54,720 tensor components agrees with the original at its float32 reading precision. The independent binary64 calculation differs by at most 2.98e-8. No elements were removed or neighbour-filled to obtain that comparison.

The exported model has 69 material groups, matching the public reference count. Grouping uses the first two orientation eigenvalues; stiffness matrices and Hill quadratic forms are averaged before recovering material constants. Each group's hardening scale averages element E1/master E. The native hardening table preserves the measured elastic knee and increasing plastic-strain samples separately from the invertible law used by the internal secant solver. Maximum relative differences across native LAW93 fields are 2.13e-5; FAIL fields still differ by up to 29.38%. The angular failure conversion remains unresolved, and the original calibration reference specimen profile has not been recovered. A fitted profile is explicitly identified when no measured profile is supplied.

| Quantity | Published reference | Independent run | Difference |
|---|---:|---:|---:|
| Chord modulus, 0.05–0.25% strain | 11,086.296 MPa | 11,086.266 MPa | −0.000271% |
| Fixed-grip peak force | 3,064.715 N | 3,108.025 N | +1.413% |
| First 3 ms force-curve RMSE | — | 1,047.219 N | 34.170% of reference peak |
| Deleted Hex8 in first affected saved frame | 54 | 60 | Different failure pattern |

Both native listings report normal termination, exit 0, without warnings or a user stop. The single-thread run took 273.6 s and the solver peak RSS was 175.6 MiB. The first affected saved frame is near 2.000 ms and the preceding intact frame is near 1.667 ms; these observations bound the deletion onset but do not locate its exact time. Forces are obtained by differentiating the native rigid-body impulse, without smoothing, and the strain uses the same 50 mm extensometer nodes and 40 mm² initial area. The reference history is a **software result**, not a physical measurement of this tensile bar. Similar stiffness and peak force do not erase the post-failure mismatch.

The actual Qt window reopened the 14.3 MB project with its PAT/XML/weld sources, displayed all 6,080 mapping rows including the final native EID, rendered the fibre field, saved one Undo/Redo operation and exported all elements into 69 groups. A reproduction-driver export produced exactly the four native input files used by the completed solve. Later independent review corrected two real workflows: explicit isotropic/weak specimen profiles now retain all three supplied orientation eigenvalues, and existing NODE/RBODY time histories are preserved byte-for-byte through fibre PART splitting. These observations use Linux Qt/VTK; original Windows application equivalence and large-model performance remain open.

## Recovered cards and explicit failure reference — 2026-12-01

The interruption recovery retrieved the original Tutorial 12 input meshes, stress–strain curve files, native material cards and public time history, plus the previous Windows product export. Their original input hashes match the earlier record. The old completed independent solver time history and its exact material-library JSON were not recovered from the examined checkpoint or retained artifacts; the earlier 34.170% force RMSE above remains the recorded result. **The API/UI recovery phase did not rerun the solver or improve the default force response.** The separate controlled experiment below applies a labelled experimental input.

Only the missing orientation mapping was recomputed: 6,080 directly accepted elements, zero filled or unmatched, and 1,296 machined faces. Its float32 tensor SHA-256 matches the retained Windows result. This took 19.96 s wall time and 699.8 MiB peak process-tree RSS with one thread. The current material was rebuilt from the same declared input assumptions; it is not labelled as the unrecovered original material JSON. The completed export was reused for the following card comparison.

| Check over the complete model | Current default vs previous product export | Current default vs public reference |
|---|---:|---:|
| 8,417 native nodes; 6,080 Hex8 connections; 69 group assignments; Mg/mm/s units | Exact | Exact |
| Largest relative nonzero LAW93 field difference | 6.16e-13 | 2.13e-5 |
| Largest relative nonzero angular FAIL field difference | 3.95e-13 | 29.3820% |
| Largest relative hardening-table field difference | 0 | 4.73e-10 |
| Largest normalized fibre-axis line-projector difference | 9.99e-15 | 1.62e-6 |

The native node count includes the two extra reference nodes outside the 8,415-node solid part. Eigenvector signs can reverse without changing a fibre line, so the orientation comparison uses normalized line projectors and retains the raw signed difference separately. Failure flags agree, and the common biaxial parameter differs by only 2.02e-10 relative. The 0° tensile failure parameter agrees within 7.67e-12 relative; the remaining angular values differ as shown below. These observations localize the substantial card mismatch to angular failure conversion; they do not prove that this parameter alone explains the complete post-failure response.

![Maximum angular tensile-failure parameter difference across all 69 material groups](fibre-failure-reference-gap.png)

The public validation page describes an alignment cap of 0.825 for PA6 GF50. The largest mapped principal value in this actual cutout is 0.800043, below both that cap and the current fitted cap, so clipping that cap does not change this model. An inverse diagnostic can reproduce the card's angular reference curve with a different principal spectrum, but inverse output is not recovered measurement or a uniquely identified physical profile. No inverse value or new default constant was added to the product.

The remaining missing input is the original calibration specimen's failure-reference orientation state, with its provenance: either the relevant through-thickness tensor profile and averaging convention, or an independently established principal spectrum for that conversion. This is separate from the moulded part's PAT/XML orientation field, which was recovered completely. The search covered the saved full checkpoint, retained Windows evaluation artifacts, the official input archive's complete 59-file listing, Tutorial 12's steps and assets, the calibration and one-/two-gate sections of the official User Manual (chapter 14 and R14.2), and the publisher's fibre validation page. These examined sources do not supply the numeric reference profile. The latest retained original-app calibration attempt stopped at file selection, so it does not establish a completed original calibration. Proprietary executable contents were not extracted or assumed to supply a redistributable default.

### Use a separately established reference

In **Fibre → Material**, leave **Use a separate failure-reference orientation** off to retain the existing specimen-profile or fitted-state reference. If an independently established reference is available:

1. Enable the option and enter the three dimensionless principal values, in descending order, nonnegative and summing to one. The 0° failure direction follows the first principal axis and 90° follows the second.
2. Enter the measurement or validated-input source. A source is required; entering arbitrary fitted-to-output values does not validate them.
3. Select **Apply failure reference to current material**. This changes the failure conversion while keeping the calibrated elastic properties, hardening data and ready orientation mapping. It does not refit or remap.
4. Save the material library entry or project, then export the separate solver copy. Pending edits block these save/export actions until applied. Invalid edits leave the last valid material and mapping intact.
5. To return to the previous reference, clear the option and Apply. The original profile/fitted reference and its explanation are restored.

The three values, source and reference basis survive material-library and project reopen and appear in the export report. Existing records without the new fields retain their prior behavior. Actual small Qt tests cover typed controls, Apply, pending/invalid edits, mapping identity, library/project save, reopen and native export; a separate fresh Python process confirms saved-project export. Tests also verify that only failure cards change and that clearing the option restores the baseline native output. These are Linux Qt tests, not a new full-model Windows or physical-response validation. The root's independent combined GUI/storage/export review passed 31 tests; the 34.17% response discrepancy remains open.

The read-only comparison can reuse recovered `mapping.npz` and its result receipt, the supplied material record and a completed export:

```bash
python scripts/reconstruction/diagnose_fibre_failure_reference.py \
  --starter /path/to/test_bar_0000.rad \
  --material /path/to/recovered-material.json \
  --mapping /path/to/mapping.npz --mapping-receipt /path/to/mapping-result.json \
  --existing-export /path/to/completed-default/test_bar_0000.rad \
  --previous /path/to/previous-product/test_bar_0000.rad \
  --reference /path/to/published/test_bar_fibre_0000.rad \
  --reference-history /path/to/published/test_bar_fibreT01 \
  --output /path/to/new-card-comparison
```

Omit `--existing-export` to write a new default export from the supplied material and mapping. This command never runs the solver, fits a reference spectrum, regenerates a mesh or recalculates orientation mapping. The recovery's first harness attempt lacked a timing executable; the first card-reader attempt then failed on a relative source path after export completed. Both failures are retained with the final results. The reader fix reused that completed export; its final read-only pass took 1.81 s and 125.1 MiB peak process-tree RSS. Raw receipts, arrays and failed attempts are under `evaluation-output/fibre-response/` for the recovery backup; the compact measurements are appended to `fibre-tutorial-validation.json`.

Official context: [User Manual 2.0.1](https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_2.0.1_User_Manual.pdf), [publisher's fibre validation](https://beidersim.com/validation-fibre.html), [Radioss LAW93](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/mat_law93_starter_r.htm) and [FAIL/ORTHBIQUAD](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/fail_orthbiquad_starter_r.htm). LAW93 supplies the orthotropic plastic response; ORTHBIQUAD's directional failure parameters refer to the material axes. The new explicit reference records a declared conversion input and does not substitute for either card's physical validation.

## Controlled reference-spectrum experiment — 2026-12-01

A subsequent experiment tested whether the angular failure-card discrepancy accounts for the large response difference. A two-parameter least-squares fit used the public reference's 69 × 7 tensile failure-card values and the unchanged product conversion/group weights. **The fit did not use the force time history.** Its inferred principal spectrum was `(0.824995264125, 0.121706358454, 0.053298377421)` (rounded). This is a reference-derived experimental input, not direct recovery of the original specimen profile, an independent measurement, or a product default. Its source and the public include's SHA-256 are stored in the experimental material record. The exported angular FAIL fields match the public cards to 3.41e-8 relative.

The experiment retains the recovered Windows export's non-failure physics byte-for-byte: nodes, connectivity, ownership, LAW93, hardening, orientation axes, grips and loading. The two original measurement blocks are added separately, copied exactly from the published Starter. The Engine changes only its end time from 20 ms to 3.04 ms; the existing 20 μs history interval, animation interval and other controls remain unchanged. The extra two history intervals beyond 3 ms preserve the centered impulse derivative at the comparison endpoint. The official `latest-20261011` runtime was obtained through the product installer; its archive and both executable hashes match the earlier completed Linux reference run. The experimental Pyramid solver was not used.

The first attempt omitted those measurement blocks. It completed the solver but produced only automatic global history channels, so force comparison failed. Its 79.94 s attempt and complete native files are preserved as `run-v1`; it is not counted as a successful response comparison. The preparation/run guards now check exact TH/RBODY and TH/NODE records, their entity IDs and all 24 explicit channels before execution. The output-only repair reused the inferred material, mapping and completed API export. The single authorized retry, `run-v2`, completed in **88.88 s total, 274.21 MiB peak process-tree RSS**, with one process/thread, against 180 s solver / 210 s whole-process / 2.5 GiB limits. Both native stages returned 0 without warnings. Eleven animation frames and all 59 printed deletion events are numerically identical between the two attempts, confirming that restoring the output channels did not change the calculated physics.

The force comparison differentiates the full native impulse histories without smoothing, then interpolates only the experimental response onto the same 150 published reference times from 0 to 2.980095567 ms. There is no time shift or extrapolation. The initial gauge length remains 50 mm and area 40 mm².

| Quantity | Published reference | Prior default, recorded 20 ms run | Inferred-reference experiment |
|---|---:|---:|---:|
| Chord modulus (MPa) | 11,086.296 | 11,086.266 | 11,086.266 |
| Peak fixed-grip force (N) | 3,064.715 | 3,108.025 | 3,064.703 |
| First 3 ms force RMSE (N) | — | 1,047.219 | 15.636 |
| RMSE / reference peak | — | 34.170% | **0.51018%** |

The peak-force difference is −0.0003901%; the largest absolute difference at the shared reference times is 48.660 N. The prior default column is the retained earlier measurement, **not a new paired default/control run**. Its complete original solver input/history was not recovered; the present experiment uses the retained Windows export whose native material values closely reproduce the current default, as quantified above.

![Unshifted full-model reaction-force comparison and residual after applying the experimental inferred reference](fibre-failure-reference-experiment.png)

The remaining error includes a different local deletion pattern. Equal deletion counts do not establish equal failure locations:

| Saved frames | Approximate time | Reference deleted Hex8 | Experiment deleted Hex8 | Common deleted IDs |
|---|---:|---:|---:|---:|
| A006 | 1.667 ms | 0 | 0 | 0 |
| A007 | 2.000 ms | 54 | 54 | 52 |
| A008–A010 | 2.333–3.000 ms | 54 | 59 | 52 |

The first observed affected frame is at 2.000115 ms in the experiment versus 2.000113 ms in the reference; each preceding A006 frame is intact. The experimental Engine log prints its earliest deletion at 1.9529 ms, but the available reference frames only bound the reference onset. No exact matching event time is claimed. At A007 the union of deleted IDs is 56; at A008–A010 it is 61. The residual material-field and axis differences were not adjusted or assigned responsibility for the remaining mismatch.

This strongly supports angular failure-reference conversion as a major contributor to this tutorial's earlier response difference. It does not identify a unique original through-thickness profile, establish an independently calibrated material, or demonstrate performance on another loading case. **The shipped default remains unchanged and its recorded 34.17% discrepancy remains open.** The usable product improvement is the explicit, sourced reference input; the 0.51018% result applies only to this disclosed reference-derived experiment.

Reproduction drivers are `scripts/reconstruction/experiment_fibre_failure_reference.py` and `scripts/reconstruction/run_fibre_failure_reference.py`. Completed inference/export preparation can be reused with `--repair-preparation`; completed native results can be reread with `--existing-run` without another solve. The final executed driver commit is `1bf053c`. `evaluation-output/fibre-response-experiment/` preserves the original missing-channel failure, its repair, both complete native runs, input differences, runtime/source hashes, raw TH/animation files, all 150 aligned numerical samples and the comparison image script. The earlier 90 recovered raw files remain unchanged. No executable or vendor input is added to Git.

An author-independent, read-only check took 0.965 s. It reused only the binary TH reader and directly evaluated the nonuniform three-point derivative, rather than calling the product's derivative/trace/comparison helpers. It obtained 15.635580868024123 N RMSE, 0.5101805435186079% normalization and 48.66045331386931 N maximum difference, and confirmed the stated A006–A010 deletion counts and ID intersections. Its frozen script, numerical arrays and log are in `fibre-response-ablation-independent-review-20261201/` in the recovery backup. Review also identified a diagnostic reuse gap: a different completed `run.json` could previously point to unrelated native inputs. The reader now compares the actual work-directory Starter and Engine hashes with both prepared input hashes before reading histories; two mismatch regressions and the matching case pass. JSON reads in both experiment drivers explicitly use UTF-8. This hardening does not alter the already verified executed inputs or require another solver run.

## Reproduce the original full validation with files you provide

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
