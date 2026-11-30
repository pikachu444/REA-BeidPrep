"""The independent resources must be available offline in both distributions."""

from pathlib import Path
import tomllib


def test_own_support_resources_are_declared_for_wheel_and_standalone():
    root = Path(__file__).resolve().parents[3]
    config = tomllib.loads((root / "pyproject.toml").read_text())
    assert config["tool"]["setuptools"]["package-data"][
        "caelab_prep.reconstruction.support"
    ] == ["*.json", "*.md", "*.html"]
    spec = (root / "scripts/packaging/portable.spec").read_text()
    for filename in ("manual.html", "notice.md", "known_issues.json"):
        assert repr(filename) in spec
        assert (root / "src/caelab_prep/reconstruction/support" / filename).is_file()
    assert "+worker_sources+support_resources" in spec
