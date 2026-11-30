"""Measurement definitions independent of the nonlinear material implementation."""

import hashlib
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.tutorial_validation import (
    TensileTrace,
    trace_statistics,
    compare_statistics,
    file_receipts,
)


def test_actual_force_area_and_extensometer_length_determine_engineering_units():
    time = np.array([0, 0.001, 0.002, 0.003, 0.004])
    extension = np.array([0, 0.05, 0.15, 0.25, 0.30])
    # 10 x 4 mm section, 50 mm extensometer length, 10 GPa elastic modulus.
    force = np.array([0, 400, 1200, 2000, 2400])
    trace = TensileTrace.from_force_extension(
        time, force, extension, gauge_length_mm=50, initial_area_mm2=40
    )
    result = trace_statistics(trace, failure_time=0.004)
    assert result["modulus_MPa"] == pytest.approx(10000)
    assert result["peak_stress_MPa"] == 60
    assert result["failure_strain"] == pytest.approx(0.006)
    assert not trace.strain.flags.writeable
    force[:] = 0
    extension[:] = 0
    assert result["peak_stress_MPa"] == 60 and trace.stress[-1] == 60


def test_true_response_requires_measured_current_area_and_cannot_silently_mix_measures():
    trace = TensileTrace.from_force_extension(
        [0, 1, 2],
        [0, 100, 200],
        [0, 1, 2],
        gauge_length_mm=10,
        initial_area_mm2=4,
        measure="true",
        current_area_mm2=[4, 3.7, 3.4],
    )
    assert trace.strain[-1] == pytest.approx(np.log(1.2))
    assert trace.stress[-1] == pytest.approx(200 / 3.4)
    with pytest.raises(ValueError, match="measures"):
        compare_statistics(
            {"measure": "true"},
            {"measure": "engineering"},
            reference_kind="physical_measurement",
        )
    with pytest.raises(ValueError, match="current area"):
        TensileTrace.from_force_extension(
            [0, 1],
            [0, 100],
            [0, 1],
            gauge_length_mm=10,
            initial_area_mm2=4,
            measure="true",
        )
    with pytest.raises(ValueError, match="initial area"):
        TensileTrace.from_force_extension(
            [0, 1],
            [0, 100],
            [0, 1],
            gauge_length_mm=10,
            initial_area_mm2=4,
            current_area_mm2=[4, 3.7],
        )


def test_no_absolute_force_or_failure_threshold_is_inferred():
    trace = TensileTrace.from_force_extension(
        [0, 1, 2, 3],
        [-0.0, -100, -200, -20],
        [0, 0.1, 0.2, 0.3],
        gauge_length_mm=50,
        initial_area_mm2=40,
        force_sign=-1,
    )
    result = trace_statistics(trace)
    assert result["peak_stress_MPa"] == 5 and result["failure_strain"] is None
    assert "no failure inferred" in result["failure_basis"]
    reverse = TensileTrace.from_force_extension(
        [0, 1, 2],
        [-0.0, -100, -200],
        [0, 0.1, 0.2],
        gauge_length_mm=50,
        initial_area_mm2=40,
        force_sign=1,
    )
    assert trace_statistics(reverse)["modulus_MPa"] < 0


def test_first_loading_crossing_does_not_sort_oscillating_time_samples():
    trace = TensileTrace(
        [0, 1, 2, 3, 4], [0, 0.003, 0.001, 0.004, 0.006], [0, 30, 8, 35, 50]
    )
    result = trace_statistics(trace)
    assert result["modulus_MPa"] == pytest.approx(10000)
    assert result["modulus_crossing_times_s"] == pytest.approx((1 / 6, 5 / 6))
    selected = trace.window(1, 4)
    assert list(selected.time) == [1, 2, 3, 4]
    with pytest.raises(ValueError, match="does not cross"):
        trace_statistics(trace, modulus_interval=(0.01, 0.02))


def test_original_solver_is_not_relabelled_as_a_physical_measurement():
    observed = {
        "measure": "engineering",
        "modulus_MPa": 11000,
        "peak_stress_MPa": 90,
        "failure_strain": None,
    }
    reference = {
        "measure": "engineering",
        "modulus_MPa": 10000,
        "peak_stress_MPa": 100,
        "failure_strain": 0.04,
    }
    result = compare_statistics(
        observed, reference, reference_kind="reference_software"
    )
    assert result["reference_kind"] == "reference_software"
    assert result["metrics"]["modulus_MPa"]["relative_difference_percent"] == 10
    assert result["metrics"]["peak_stress_MPa"]["relative_difference_percent"] == -10
    assert result["metrics"]["failure_strain"]["status"] == "not_comparable"
    with pytest.raises(ValueError, match="Reference kind"):
        compare_statistics(observed, reference, reference_kind="validated")


@pytest.mark.parametrize(
    "time,strain,stress",
    [
        ([0, 0], [0, 1], [0, 1]),
        ([0, 1], [0, 1], [0, np.nan]),
        ([0, 1], [0, 1, 2], [0, 1]),
        ([0], [0], [0]),
    ],
)
def test_trace_rejects_nonfinite_or_ambiguous_samples(time, strain, stress):
    with pytest.raises(ValueError):
        TensileTrace(time, strain, stress)


def test_file_receipt_hashes_exact_selected_input_and_never_writes_it(tmp_path):
    file = tmp_path / "own.csv"
    data = b"strain,stress\n0,0\n.01,20\n"
    file.write_bytes(data)
    receipt = file_receipts({"measured_0": file})
    assert receipt["measured_0"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert receipt["measured_0"]["bytes"] == len(data) and file.read_bytes() == data


def test_native_impulse_is_differentiated_and_units_are_converted():
    from types import SimpleNamespace
    from caelab_prep.reconstruction.results.contracts import HistoryCurve
    from caelab_prep.reconstruction.fibre.tutorial_validation import (
        history_tensile_trace,
    )

    time = np.array([0.0, 1.0, 2.0, 3.0])
    curves = (
        HistoryCurve(
            "impulse",
            time,
            -2 * time,
            quantity="impulse",
            measure="impulse",
            unit="N*s",
            time_unit="ms",
        ),
        HistoryCurve(
            "lower", time, np.zeros(4), quantity="length", unit="m", time_unit="ms"
        ),
        HistoryCurve(
            "upper", time, time * 0.0001, quantity="length", unit="m", time_unit="ms"
        ),
    )
    result = history_tensile_trace(
        SimpleNamespace(curves=curves),
        force_channel="impulse",
        lower_displacement_channel="lower",
        upper_displacement_channel="upper",
        gauge_length_mm=10,
        initial_area_mm2=20,
        force_sign=-1,
    )
    np.testing.assert_allclose(result.time, time * 0.001)
    np.testing.assert_allclose(result.stress, 100)
    np.testing.assert_allclose(result.strain, time * 0.01)


def test_history_trace_rejects_wrong_quantity_duplicate_and_unknown_units():
    from dataclasses import replace
    from types import SimpleNamespace
    from caelab_prep.reconstruction.results.contracts import HistoryCurve, ResultError
    from caelab_prep.reconstruction.fibre.tutorial_validation import (
        history_tensile_trace,
    )

    force = HistoryCurve(
        "force", [0, 1], [0, 1], quantity="force", unit="N", time_unit="s"
    )
    lo = HistoryCurve("lo", [0, 1], [0, 0], quantity="length", unit="mm", time_unit="s")
    hi = replace(lo, name="hi", values=np.array([0, 0.1]))
    kwargs = dict(
        force_channel="force",
        lower_displacement_channel="lo",
        upper_displacement_channel="hi",
        gauge_length_mm=10,
        initial_area_mm2=20,
        force_sign=1,
    )
    with pytest.raises(ValueError, match="Ambiguous"):
        history_tensile_trace(SimpleNamespace(curves=(force, lo, hi, lo)), **kwargs)
    with pytest.raises(ValueError, match="declared displacements"):
        history_tensile_trace(
            SimpleNamespace(curves=(force, replace(lo, quantity="velocity"), hi)),
            **kwargs,
        )
    with pytest.raises(ResultError, match="unsupported unit"):
        history_tensile_trace(
            SimpleNamespace(curves=(replace(force, unit="unknown"), lo, hi)), **kwargs
        )


def test_mapping_model_exposes_every_row_without_item_allocation(qt_app):
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from caelab_prep.ui.reconstruction_fibre import MappingTableModel

    count = 6080
    mapping = SimpleNamespace(
        element_ids=np.arange(count) + 100001,
        status=np.full(count, "accepted"),
        source_ids=np.arange(count) + 1,
        reasons=np.full(count, "accepted"),
    )
    model = MappingTableModel()
    model.set_mapping(mapping)
    assert model.rowCount() == count
    assert model.data(model.index(count - 1, 0), Qt.DisplayRole) == str(100000 + count)


def test_whole_trace_error_exposes_failure_tail_despite_identical_peak():
    from caelab_prep.reconstruction.fibre.tutorial_validation import compare_time_traces

    reference = TensileTrace([0, 1, 2, 3], [0, 0.001, 0.002, 0.003], [0, 10, 20, 0])
    observed = TensileTrace([0, 1, 2, 3], [0, 0.001, 0.002, 0.003], [0, 10, 20, 20])
    result = compare_time_traces(observed, reference)
    assert result["RMSE_MPa"] == 10
    assert result["normalized_RMSE_percent_of_reference_peak"] == 50
    assert result["max_absolute_difference_MPa"] == 20
    assert result["samples"] == 4
    # Different sampling uses shared reference times only, with no extrapolation.
    partial = TensileTrace([0.5, 1.5, 2.5], [0.0005, 0.0015, 0.0025], [5, 15, 25])
    assert compare_time_traces(partial, reference)["samples"] == 2
    with pytest.raises(ValueError, match="shared reference"):
        compare_time_traces(TensileTrace([4, 5], [0.004, 0.005], [1, 2]), reference)
    with pytest.raises(ValueError, match="measures"):
        compare_time_traces(
            TensileTrace([0, 1], [0, 0.001], [0, 10], "true"), reference
        )
