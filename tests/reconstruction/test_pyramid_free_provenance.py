from hashlib import sha256

import numpy as np
import pytest

from caelab_prep.adapters.pyramid_free_provenance import (
    bind_gmsh_seed, digest, validate_seed_source,
)


@pytest.mark.parametrize("suffix", [".npz", ".msh"])
def test_seed_fingerprint_rejects_another_cad_even_with_equal_summary(tmp_path, suffix):
    original = tmp_path / "original.brep"
    other = tmp_path / "translated.brep"
    original.write_bytes(b"original same-volume same-face-count CAD")
    other.write_bytes(b"translated same-volume same-face-count CAD")
    seed = tmp_path / ("seed" + suffix)
    if suffix == ".npz":
        np.savez_compressed(seed, source_sha256=np.asarray(digest(original)))
    else:
        seed.write_bytes(b"$MeshFormat\n4.1 1 8\n")
        bind_gmsh_seed(seed, original)
    assert validate_seed_source(seed, original)["cad_sha256"] == digest(original)
    with pytest.raises(ValueError, match="different original CAD"):
        validate_seed_source(seed, other, record={"sha256": digest(other)})


def test_legacy_replay_requires_the_original_direct_generation_hash_pair(tmp_path):
    original = tmp_path / "original.brep"
    original.write_bytes(b"old CAD bytes")
    seed = tmp_path / "seed.npz"
    np.savez_compressed(seed, points=np.zeros((4, 3)))
    record = dict(accepted=True, method="ordered-simplex-thirding", seed="Netgen OCC",
                  input="original.brep", sha256=digest(original),
                  seed_checkpoint_sha256=digest(seed))
    binding = validate_seed_source(seed, original, record=record)
    assert binding["kind"] == "legacy_generation_record"
    assert validate_seed_source(seed, original, record={"seed_source_binding": binding}) == binding
    for invalid in (None, dict(record, seed="REA Tet4 checkpoint"),
                    dict(record, input="previous.npz"),
                    dict(record, sha256=sha256(b"other CAD").hexdigest()),
                    dict(record, reference_cad={"sha256": "0" * 64}),
                    dict(record, seed_checkpoint_sha256="0" * 64)):
        with pytest.raises(ValueError, match="no verified original CAD"):
            validate_seed_source(seed, original, record=invalid)


def test_legacy_record_cannot_override_embedded_mismatch(tmp_path):
    original = tmp_path / "original.brep"
    original.write_bytes(b"CAD bytes")
    seed = tmp_path / "seed.npz"
    np.savez_compressed(seed, source_sha256=np.asarray("0" * 64))
    record = dict(accepted=True, method="ordered-simplex-thirding", seed="Netgen OCC",
                  input="original.brep", sha256=digest(original),
                  seed_checkpoint_sha256=digest(seed))
    with pytest.raises(ValueError, match="different original CAD"):
        validate_seed_source(seed, original, record=record)
