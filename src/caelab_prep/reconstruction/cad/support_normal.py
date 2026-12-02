"""Explicit normal solver selection for conservative original-solid rechecks."""
from .boundary_distance import BoundaryNormalMedialSolver


class SupportRayNormalMedialSolver(BoundaryNormalMedialSolver):
    """Retain normal/first-exit/trim search while selecting its solid classifier."""

    def __init__(self, solid, source_face, support_groups, tolerance=1e-7, check=None):
        from .support_classification import SupportRayClassifier
        super().__init__(solid, source_face, support_groups, tolerance, check)
        self.classifier = SupportRayClassifier(solid, check)
