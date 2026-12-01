"""Two documented property choices on the same five-node affine patch.

This is an independent solver experiment, never a supported mesh exporter.
"""
import importlib.util
import csv
import json
import argparse
from pathlib import Path
import resource

REPO = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--installation", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
ROOT = args.output.resolve()
ROOT.mkdir(parents=True, exist_ok=True)
spec = importlib.util.spec_from_file_location("mixed_probe", REPO / "tests/test_generated_mixed_solver.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
installation = args.installation.resolve()
binaries = tuple(installation / "exec" / name for name in
                 ("starter_linux64_gf", "engine_linux64_gf", "th_to_csv_linux64_gf"))
original_deck = probe._deck
resource.setrlimit(resource.RLIMIT_AS, (int(2.5 * 1024**3), int(2.5 * 1024**3)))
resource.setrlimit(resource.RLIMIT_CPU, (120, 120))

reports = []
for isolid, ismstr, icpre, iframe in ((17, 4, 3, 1), (18, 0, 3, 2)):
    def deck(kind, mode, ignored):
        text, volumes, bricks = original_deck(kind, mode, 17)
        lines = text.splitlines(keepends=True)
        index = lines.index("/PROP/SOLID/1\n") + 2
        lines[index] = probe._integers(isolid, ismstr, 0, icpre, 0, 0, 1000, iframe).rstrip("\n") + probe._reals(0)
        text = "".join(lines).replace(probe._integers("SX", "SY", "SZ", "SXY", "IE", "VOL"),
                                    probe._integers("SX", "SY", "SZ", "SXY", "IE", "VOL", "DENS"))
        return text, volumes, bricks
    probe._deck = deck
    for mode in ("extension", "shear"):
        suffix = "-autoismstr" if ismstr == 0 else ""
        folder = ROOT / f"isolid{isolid}-icpre{icpre}-iframe{iframe}{suffix}-{mode}"
        if folder.exists():
            assert (folder / "patch_0000.rad").read_text() == deck("pyramid", mode, isolid)[0]
            starter_log = (folder / "starter.log").read_text()
            assert "NORMAL TERMINATION" in starter_log and "0 WARNING(S)" in starter_log
            assert "0 ERROR(S)" in starter_log
            assert "NORMAL TERMINATION" in (folder / "engine.log").read_text()
            with (folder / "patchT01.csv").open() as stream:
                rows = [{k:float(v) for k,v in r.items() if k and v} for r in csv.DictReader(stream)]
            assert len(rows) >= 8 and rows[-1]["time"] >= .8 * probe._DURATION
        else:
            folder.mkdir(exist_ok=False)
            rows, volumes, bricks, _ = probe._run(folder, (installation, binaries), "pyramid", mode, isolid)
        row = rows[-1]
        values = probe._variables(row, "Solids", 1)
        strain = probe._STRAIN_RATE * row["time"]
        modulus = probe._E * (1 - probe._NU) / ((1 + probe._NU) * (1 - 2 * probe._NU)) if mode == "extension" else probe._E / (2 * (1 + probe._NU))
        determinant = 1 + strain if mode == "extension" else 1
        report = {"folder": str(folder), "isolid": isolid, "ismstr": ismstr, "icpre": icpre, "iframe": iframe,
                  "mode": mode, "observed": row, "physical_volume_mm3": 1 / 3,
                  "mass_ratio": row["MASS"] / (probe._RHO / 3),
                  "energy_ratio": row["INTERNAL ENERGY"] / (.5 * modulus * strain**2 / 3),
                  "mean_stress_ratio": values[0 if mode == "extension" else 3] / (modulus * strain),
                  "volume_ratio": values[6] / (determinant / 3),
                  "density_ratio": values[5] / (probe._RHO / determinant),
                  "integration_point_stress_ratios": [v / (modulus * strain) for v in probe._variables(row, "Integration points", 1)]}
        (folder / "independent-summary.json").write_text(json.dumps(report, indent=2) + "\n")
        reports.append(report)
        print({k:v for k,v in report.items() if k not in ("observed", "integration_point_stress_ratios")}, flush=True)
(ROOT / "property-options.json").write_text(json.dumps(reports, indent=2) + "\n")
