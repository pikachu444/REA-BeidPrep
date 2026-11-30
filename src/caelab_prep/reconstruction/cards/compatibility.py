"""Version comparison of public native-format generators, without CFG source."""
from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class FormatComparison:
    keyword: str
    source_version: int
    target_version: int
    status: str
    profiles: tuple[dict, ...]
    solver_semantics_checked: bool = False


class FormatVersions:
    def __init__(self, manifest):
        self.keywords = manifest["keywords"]
        self.profiles = manifest["profiles"]
        self.keys = sorted(self.keywords, key=len, reverse=True)

    @classmethod
    def builtin(cls):
        return cls(json.loads(Path(__file__).with_name("radioss_version_formats.json").read_text()))

    def compare(self, header, source_version, target_version=2026):
        token = header.strip().split()[0].upper() if header.strip() else ""
        keyword = next((key for key in self.keys if token == key or token.startswith(key + "/")), token)
        profiles = self.keywords.get(keyword, ())
        newest = {}
        for path in profiles:
            directory, relative = path.split("/", 1)
            revision = int(directory.removeprefix("radioss"))
            if revision <= target_version and (relative not in newest or revision > newest[relative][0]):
                newest[relative] = (revision, path)
        compared = []
        for revision, path in newest.values():
            profile = self.profiles[path]
            snapshots = {int(version): value for version, value in profile["versions"].items()}
            before = max((v for v in snapshots if v <= source_version), default=None)
            after = max((v for v in snapshots if v <= target_version), default=None)
            same = None if before is None or after is None else snapshots[before] == snapshots[after]
            compared.append({"source": profile["source"], "before_block": before, "after_block": after, "same": same})
        status = ("unknown" if not compared or any(item["same"] is None for item in compared) else
                  "same_format" if all(item["same"] for item in compared) else "changed_format")
        return FormatComparison(keyword, source_version, target_version, status, tuple(compared))
