import numpy as np
import pytest
from caelab_prep.reconstruction.fibre import Orthotropy, HardeningCurve
from caelab_prep.reconstruction.fibre.calibration import CalibrationRequest, calibrate
from caelab_prep.reconstruction.fibre.micromechanics import (
    volume_fraction,
    mori_tanaka,
    oriented_stiffness,
    directional_modulus,
)


@pytest.fixture(scope="module")
def fibre_material():
    matrix = Orthotropy.isotropic(2800, 0.35, 1200)
    fibre = Orthotropy.isotropic(73000, 0.22, 2500)
    tensor = np.diag([0.73, 0.24, 0.03])
    ud = mori_tanaka(matrix, fibre, volume_fraction(0.3, 2500, 1200), 20)
    e = directional_modulus(oriented_stiffness(ud, tensor), 0)
    curve = HardeningCurve.bilinear(e, 80, e * 0.06, 0.08, 4).curve
    request = CalibrationRequest(
        "Synthetic material",
        "PA6",
        "glass",
        0.3,
        "dry",
        23,
        "plate",
        "extensometer",
        {0: curve},
        matrix,
        fibre,
        "Independent synthetic validation inputs",
        ((1.0, tensor),),
        "Known synthetic profile",
    )
    return calibrate(request)
