"""Moveable, trusted-local pause points for the CAD worker's serial Tet quality pass."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from .cad_mesh_archive import CadMeshArchive
from .cad_mesh_job import CadMeshJob, CadMeshRequest, source_digest


class CadOptimizerRecovery:
    """The source and original generation settings travel with the pending native call."""

    marker = "tet-optimizer.json"

    @staticmethod
    def _request(source, options):
        if not isinstance(options, dict):
            raise ValueError("The Tet optimizer checkpoint requires recorded CAD meshing settings.")
        options = deepcopy(options)
        for key in ("face_sizes", "edge_seeds"):
            if options.get(key) is not None:
                options[key] = {int(identity): value for identity, value in options[key].items()}
        request = CadMeshRequest.create(source, **options)
        if request._settings["dimension"] != 3 or request._settings["threads"] != 1:
            raise ValueError("Choose a complete solid Tet mesh and one mesher thread for exact recovery.")
        return request, options

    @classmethod
    def prepare(cls, source, options, parent, *, cancel=None):
        """Return a pause point, or the ready candidate when no quality call is due."""
        request, options = cls._request(source, options)
        parent = Path(parent).expanduser().resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix=".cad-tet-optimizer-", dir=parent) as temporary:
            staged = Path(temporary) / "checkpoint"
            staged.mkdir()
            state = staged / "pending.ngopt"
            controls = {"action": "pause", "file": str(state), "original_source": str(request.source)}
            mesh = CadMeshJob(request).run(cancel=cancel, optimizer_checkpoint=controls)
            if mesh is not None:
                return CadMeshArchive(mesh, options)
            snapshot = staged / ("source" + request.suffix)
            shutil.copyfile(request.source, snapshot)
            if source_digest(snapshot) != request.source_hash:
                raise ValueError("The source changed while preparing the Tet optimizer checkpoint.")
            record = {"format": "caelab-cad-tet-optimizer/1", "source": snapshot.name,
                      "source_sha256": request.source_hash, "source_original_path": str(request.source),
                      "options": options, "state_sha256": source_digest(state)}
            (staged / cls.marker).write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf8")
            CadMeshJob._check_cancelled(cancel)
            destination = parent / ("tet-optimizer-" + uuid4().hex)
            staged.rename(destination)
        return destination / cls.marker

    @classmethod
    def resume(cls, selected, *, cancel=None):
        marker = Path(selected).expanduser().resolve(strict=True)
        if marker.is_dir():
            marker = marker / cls.marker
        if marker.name != cls.marker or marker.stat().st_size > 1024 * 1024:
            raise ValueError("Choose the tet-optimizer.json in your saved Tet optimizer folder.")
        meta = json.loads(marker.read_text(encoding="utf8"))
        if not isinstance(meta, dict) or meta.get("format") != "caelab-cad-tet-optimizer/1":
            raise ValueError("Unsupported Tet optimizer checkpoint format.")
        if meta.get("source") not in {"source.step", "source.stp", "source.iges", "source.brep"}:
            raise ValueError("Invalid CAD source in the Tet optimizer checkpoint.")
        origin = meta.get("source_original_path")
        if not isinstance(origin, str) or not Path(origin).is_absolute():
            raise ValueError("Missing original CAD path in the Tet optimizer checkpoint.")
        source = marker.parent / meta["source"]
        state = marker.parent / "pending.ngopt"
        if source.is_symlink() or state.is_symlink():
            raise ValueError("The CAD source and optimizer state must be files in the selected folder.")
        request, options = cls._request(source, meta["options"])
        if request.source_hash != meta["source_sha256"] or source_digest(state) != meta["state_sha256"]:
            raise ValueError("The saved CAD source or pending Tet optimizer state changed.")
        controls = {"action": "resume", "file": str(state), "original_source": origin}
        result = CadMeshJob(request).run(cancel=cancel, optimizer_checkpoint=controls)
        result.report["source_original_path"] = origin
        return CadMeshArchive(result, options)
