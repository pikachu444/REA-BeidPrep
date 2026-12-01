"""Explicit, measured solver capabilities for generated native models.

This registry does not change the released 20261011 element profile. The
experimental entry identifies a measured pair of Linux executables, not a
filename, a user's version label, or every build from the same source.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys

from ..cae_core.errors import PrepError


EXPERIMENTAL_PYRAMID_PROFILE_ID = "opencourant-pyramid5-law1-20261201-linux64-dp"
EXPERIMENTAL_PYRAMID_LABEL = "실험 Pyramid5 · 검증된 Linux solver"
EXPERIMENTAL_PYRAMID_LIMITS = (
    "소형 선형탄성 시험용: LAW1, Isolid17, Ismstr4, Linux 배정도, 1 프로세스·1 스레드.\n"
    "미지원: 큰 변형·소성·접촉·파괴·열해석·질량 조정·ALE·MPI·Windows.\n"
    "별도로 빌드하고 검증한 Starter와 Engine을 함께 선택해야 합니다."
)
_REQUIREMENT_PREFIX = "# REA solver requirement "
_STARTER_SHA256 = "14c7a0005c437822b5837e2da9e5b6120d633131aa2223e4f48b60783fdc9099"
_ENGINE_SHA256 = "7da360219d105dacdaec637d934672a149fb231bfc7f18c1874ef80ef6514c05"
_SOURCE_PATCH = "d89afa395"


def _fail(message):
    raise PrepError("solver_profile_mismatch", message)


def _profile_requirement():
    return {"schema_version": 1, "profile_id": EXPERIMENTAL_PYRAMID_PROFILE_ID,
            "starter_sha256": _STARTER_SHA256, "engine_sha256": _ENGINE_SHA256,
            "source_patch": _SOURCE_PATCH, "material": "LAW1", "isolid": 17,
            "ismstr": 4, "precision": "double", "processes": 1, "threads": 1,
            "scope": "structural-lagrange-small-deformation"}


@dataclass(frozen=True)
class SolverSelection:
    profile_id: str
    starter_executable: str
    engine_executable: str
    starter_sha256: str
    engine_sha256: str

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            _fail("저장된 solver 선택 정보가 올바르지 않습니다.")
        if not all(isinstance(v, str) and v for v in value.values()):
            _fail("solver 선택에는 프로필과 두 실행 파일의 경로·해시가 필요합니다.")
        return cls(**value)


def executable_sha256(path):
    path = Path(path).expanduser().resolve()
    try:
        before = path.stat()
        if not path.is_file() or not os.access(path, os.X_OK):
            _fail(f"solver 실행 파일이 아닙니다: {path}")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        after = path.stat()
    except OSError as exc:
        _fail(f"solver 실행 파일을 읽을 수 없습니다: {path}: {exc}")
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, key) != getattr(after, key) for key in fields):
        _fail(f"확인 중 solver 실행 파일이 변경되었습니다: {path}")
    return str(path), digest.hexdigest()


def _check_profile(profile_id, processes, threads):
    if profile_id != EXPERIMENTAL_PYRAMID_PROFILE_ID:
        _fail(f"검증된 실험 solver 프로필이 아닙니다: {profile_id}")
    if sys.platform != "linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        _fail("실험 Pyramid5 solver는 Linux x86_64 배정도에서만 검증했습니다.")
    if type(processes) is not int or type(threads) is not int or processes != 1 or threads != 1:
        _fail("실험 Pyramid5 solver는 1 프로세스·1 스레드만 지원합니다.")


def select_solver_profile(profile_id, starter_executable, engine_executable, *, processes=1, threads=1):
    _check_profile(profile_id, processes, threads)
    starter, starter_hash = executable_sha256(starter_executable)
    engine, engine_hash = executable_sha256(engine_executable)
    if (starter_hash, engine_hash) != (_STARTER_SHA256, _ENGINE_SHA256):
        _fail("선택한 Starter·Engine이 함께 검증한 실험 바이너리 쌍과 다릅니다. "
              "기존 배포본이나 다른 재빌드를 이 프로필로 실행할 수 없습니다.")
    return SolverSelection(profile_id, starter, engine, starter_hash, engine_hash)


def verify_solver_selection(selection, *, processes=1, threads=1):
    if isinstance(selection, dict):
        selection = SolverSelection.from_dict(selection)
    if not isinstance(selection, SolverSelection):
        _fail("Pyramid5의 실험 solver를 명시적으로 선택해야 합니다.")
    actual = select_solver_profile(selection.profile_id, selection.starter_executable,
                                   selection.engine_executable, processes=processes, threads=threads)
    if actual != selection:
        _fail("선택 후 solver 실행 파일 또는 해시 정보가 변경되었습니다.")
    return actual


def requirement_for_selection(selection):
    verify_solver_selection(selection)
    return _profile_requirement()


def validate_requirement(requirement):
    expected = _profile_requirement()
    if (not isinstance(requirement, dict) or requirement != expected or
            any(type(requirement[key]) is not type(value) for key, value in expected.items())):
        _fail("모델의 solver 요구조건이 이 실험 프로필과 일치하지 않습니다.")
    return dict(requirement)


def requirement_comment(requirement):
    """A retained RAD comment; place after the mandatory #RADIOSS header."""
    return _REQUIREMENT_PREFIX + json.dumps(validate_requirement(requirement), sort_keys=True, separators=(",", ":"))


def requirements_in_bytes(data):
    if b"REA solver requirement" not in data:
        return []
    result = []
    for line in data.decode("latin1").splitlines():
        if line.lstrip().startswith(_REQUIREMENT_PREFIX.rstrip()):
            try:
                value = json.loads(line.lstrip()[len(_REQUIREMENT_PREFIX):])
            except (ValueError, TypeError) as exc:
                raise PrepError("solver_profile_mismatch", "모델의 solver 요구조건 주석을 읽을 수 없습니다.") from exc
            result.append(validate_requirement(value))
    return result


def validate_pyramid_profile_decks(contents):
    """Check actual snapshotted cards, including all resolved INCLUDE data.

    Accept the measured structural subset. Unknown physical cards are refused;
    an experimental label is never evidence that arbitrary RAD options work.
    """
    from ..radioss.deck import DeckResource
    materials, properties, parts, element_parts = {}, {}, {}, set()
    element_count = 0
    for name, data in contents:
        deck = DeckResource(data, name=name, is_include=True)
        for card in deck.cards:
            key = card.keyword.upper().strip("/").split("/")
            family = key[0]
            rows = [deck.lines[i].rstrip("\r\n") for i in card.data]
            try:
                if family == "MAT":
                    if len(key) != 3 or key[1] not in {"LAW1", "ELAST"}:
                        _fail(f"실험 프로필은 LAW1만 지원합니다: {card.keyword}")
                    identifier = int(key[2])
                    density = float(rows[1][:20])
                    young, poisson = float(rows[2][:20]), float(rows[2][20:40])
                    if identifier in materials or not all(map(math.isfinite, (density, young, poisson))) or density <= 0 or young <= 0 or not -1 < poisson < .5:
                        _fail("중복 또는 잘못된 LAW1 재료입니다.")
                    if any(line.strip() for line in rows[3:]) or rows[2][40:].strip() or rows[1][20:].strip():
                        _fail("실험 LAW1의 추가 열/재료 옵션은 검증하지 않았습니다.")
                    materials[identifier] = (density, young, poisson)
                elif family == "PROP":
                    if len(key) != 3 or key[1] not in {"SOLID", "TYPE14"}:
                        _fail(f"실험 프로필은 SOLID 속성만 지원합니다: {card.keyword}")
                    identifier = int(key[2])
                    integers = [int(rows[1][i:i+10].strip() or "0") for i in range(0,80,10)]
                    if integers != [17,4,0,0,0,0,1000,1]:
                        _fail("실험 Pyramid5는 Isolid17·Ismstr4·기본 구조 Lagrange 옵션만 지원합니다.")
                    if float(rows[1][80:].strip() or "0") != 0 or identifier in properties:
                        _fail("실험 SOLID의 추가 회전/질량 옵션 또는 중복 속성은 지원하지 않습니다.")
                    values = [float(line[i:i+20].strip() or "0") for line in rows[2:] for i in range(0,len(line),20)]
                    if (not all(map(math.isfinite, values)) or len(values) != 10 or
                            tuple(values[:2]) not in {(1.1,.05),(1e-12,1e-12)} or
                            values[2] != .1 or any(v != 0 for v in values[3:])):
                        _fail("실험 SOLID의 열·보정·추가 옵션은 검증하지 않았습니다.")
                    properties[identifier] = (17,4)
                elif family == "PART":
                    identifier = int(key[1]); fields = [int(rows[1][i:i+10].strip() or "0") for i in range(0,len(rows[1]),10)]
                    if identifier in parts or len(fields)<2 or any(fields[2:]) or any(line.strip() for line in rows[2:]):
                        _fail("실험 PART의 추가 모델 옵션 또는 중복 ID는 지원하지 않습니다.")
                    parts[identifier] = tuple(fields[:2])
                elif family in {"BRICK", "TETRA4"}:
                    element_parts.add(int(key[1])); element_count += len(rows)
                    count = 8 if family == "BRICK" else 4
                    for row in rows:
                        fields = [int(row[i:i+10]) for i in range(0,len(row),10) if row[i:i+10].strip()]
                        if len(fields) != count+1 or any(x <= 0 for x in fields):
                            _fail("실험 solid 연결에는 완전한 양의 절점 ID가 필요합니다.")
                        conn=fields[1:]
                        if len(set(conn)) != count and not (family == "BRICK" and len(set(conn[:4]))==4 and len(set(conn[4:]))==1 and conn[4] not in conn[:4]):
                            _fail("실험 BRICK은 Hex8 또는 명시적인 다섯 절점 Pyramid 매핑만 지원합니다.")
                elif family in {"BEGIN", "END", "NODE", "TITLE", "UNIT", "FUNCT", "BCS", "IMPDISP", "TFILE", "PRINT", "RFILE", "RUN"}:
                    continue
                elif family == "GRNOD" and len(key)>1 and key[1] in {"NODE", "PART"}:
                    continue
                elif family == "INIVEL" and len(key)>1 and key[1] == "TRA":
                    continue
                elif family == "TH":
                    continue
                elif family == "ANIM" and len(key)>1 and key[1] in {"DT", "VECT", "BRICK", "ELEM", "NODA"}:
                    continue
                elif family == "DT" and len(key)==1:
                    if not rows or len(rows[0].split()) != 2 or not 0<float(rows[0].split()[0])<=.9 or float(rows[0].split()[1])!=0:
                        _fail("실험 프로필은 질량 조정 없는 기본 시간간격만 지원합니다.")
                else:
                    _fail(f"실험 Pyramid5에서 검증하지 않은 해석 옵션입니다: {card.keyword}")
            except (IndexError, ValueError) as exc:
                raise PrepError("solver_profile_mismatch", f"실험 solver 조건을 읽을 수 없습니다: {name}: {card.keyword}") from exc
    if not element_count or not element_parts <= parts.keys() or any(prop not in properties or mat not in materials for prop,mat in parts.values()):
        _fail("실험 solid의 재료·속성·파트 연결이 완전하지 않습니다.")
    return {"profile_id": EXPERIMENTAL_PYRAMID_PROFILE_ID, "material_count":len(materials),
            "property_count":len(properties), "part_count":len(parts), "element_count":element_count,
            "scope":"structural-lagrange-small-deformation"}
