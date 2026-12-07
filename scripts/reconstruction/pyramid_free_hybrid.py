"""Compatibility entry point for the installed pyramid-free meshing worker."""
from caelab_prep.adapters.pyramid_free_worker import (
    build, cad_seed, checkpoint_seed, fresh_netgen_seed, main,
    original_cad_reference, save_report,
)

if __name__ == "__main__":
    main()
