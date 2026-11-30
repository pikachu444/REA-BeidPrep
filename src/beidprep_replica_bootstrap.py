"""Unique launcher: reject a shared Python environment before importing the app.

The application deliberately retains its internal ``caelab_prep`` namespace.
That namespace must live in this product's standalone bundle or dedicated venv.
Distribution and command names alone do not make a shared namespace co-installable.
"""

from __future__ import annotations
import importlib.metadata
import importlib.util
from pathlib import Path
import sys
import os
import re


def isolate_child_environment():
    """Keep later Python workers from reintroducing ambient app namespaces.

    -I isolates this interpreter, but its environment and cwd survive in
    subprocesses. Workers may add their own exact source root afterwards.
    Only this process and its descendants are changed, never OS/user settings.
    """
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE"):
        os.environ.pop(name, None)
    os.environ["PYTHONSAFEPATH"] = "1"
    os.environ["PYTHONNOUSERSITE"] = "1"


def assert_isolated_runtime(distributions=None):
    if getattr(sys, "frozen", False):
        return  # The bundle's imports were checked against its archived source.
    if distributions is None:
        # Name-based discovery also recognizes a legacy dist-info/egg-info
        # directory whose METADATA has become incomplete or inconsistent.
        conflicts = [
            str(d.locate_file(""))
            for d in importlib.metadata.distributions(name="caelab-prep")
        ]
        distributions = importlib.metadata.distributions()
    else:
        conflicts = []
    for distribution in distributions:
        if not str(distribution.metadata.get("Name", "")).strip():
            raise RuntimeError(
                "Cannot verify this Python environment because installed distribution metadata is incomplete. The environment was preserved; use a separate verified BeidPrep Replica environment."
            )
        name = re.sub(
            r"[-_.]+", "-", str(distribution.metadata.get("Name", "")).lower()
        )
        if name == "caelab-prep":
            conflicts.append(str(distribution.locate_file("")))
    if conflicts:
        raise RuntimeError(
            "BeidPrep Replica cannot run in a Python environment containing the separate caelab-prep distribution. Use its dedicated .venv-beidprep-replica or standalone bundle. No existing environment or user data was changed. Conflicting distribution: "
            + ", ".join(dict.fromkeys(conflicts))
        )


def assert_application_origin():
    spec = importlib.util.find_spec("caelab_prep")
    expected = Path(__file__).resolve().parent / "caelab_prep" / "__init__.py"
    if spec is None or not spec.origin or Path(spec.origin).resolve() != expected:
        raise RuntimeError(
            "The application namespace is outside this BeidPrep Replica installation. Use the unique beidprep-replica launcher in its dedicated environment."
        )


def main(argv=None):
    try:
        isolate_child_environment()
        assert_isolated_runtime()
        assert_application_origin()
        from caelab_prep.product_identity import PRODUCT_SLUG

        if PRODUCT_SLUG != "beidprep-replica":
            raise RuntimeError(
                "Unexpected application namespace. Use the dedicated BeidPrep Replica environment."
            )
        arguments = list(sys.argv[1:] if argv is None else argv)
        if arguments and arguments[0] == 'geometry-setup':
            from caelab_prep.reconstruction.geometry_install import main as geometry_main
            return geometry_main(arguments[1:])
        from caelab_prep.cli import main as application_main

        return application_main(argv)
    except (RuntimeError, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


def entrypoint():
    # A console script is normally started without -I; ignore foreign PYTHONPATH
    # and user-site hooks before the shared application namespace is imported.
    if not getattr(sys, "frozen", False) and not sys.flags.isolated:
        os.execv(
            sys.executable,
            [sys.executable, "-I", "-m", "beidprep_replica_bootstrap", *sys.argv[1:]],
        )
    return main()


if __name__ == "__main__":
    raise SystemExit(entrypoint())
