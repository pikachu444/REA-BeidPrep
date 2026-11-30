"""Standalone result loading and time-history mathematics; no Workbench install."""
from .contracts import HistoryCurve, HistoryDataset, Provenance, ResultError, ResultField, ResultFrame, ResultTable
from .readers import read_animation, read_frame, read_history, read_history_series, read_vtu
from .history import (align, combine, convert_units, derivative, export_csv, integral,
                      impulse_to_force, resample, scale_offset, statistics, validate_log_axis,
                      value_at, xy)
from .tensors import derived_tensor, rotate_tensor, tensor_matrix

__all__ = ["HistoryCurve", "HistoryDataset", "Provenance", "ResultError", "ResultField", "ResultFrame", "ResultTable",
           "read_animation", "read_frame", "read_history", "read_history_series", "read_vtu", "align", "combine", "convert_units",
           "derivative", "export_csv", "integral", "impulse_to_force", "resample", "scale_offset",
           "statistics", "validate_log_axis", "value_at", "xy", "derived_tensor", "rotate_tensor", "tensor_matrix"]
