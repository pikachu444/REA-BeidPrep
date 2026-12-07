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
EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID = "opencourant-solid-wedge6-law1-20261207-linux64-dp"
EXPERIMENTAL_SOLID_WEDGE_LABEL = "실험 솔리드 Wedge6 · 검증된 Linux solver"
EXPERIMENTAL_SOLID_WEDGE_LIMITS = (
    "소형 선형탄성 시험용: Hex8·솔리드 Wedge6·Tet4, LAW1, Isolid17, Ismstr4.\n"
    "Linux 배정도, 1 프로세스·1 스레드. 별도로 검증한 Starter·Engine 쌍이 필요합니다.\n"
    "미지원: Pyramid5·thick shell·큰 변형·소성·접촉·파괴·열·질량 조정·ALE·MPI·Windows."
)
# Actual Linux DP pair passed six affine cases and the three-free-DOF patch.
_WEDGE_STARTER_SHA256 = "cec537afac28aa08f70b06ab2ac73c0057de196478bdc24641c38377534e05fa"
_WEDGE_ENGINE_SHA256 = "852ed566ec6b4c8fc4dc0b50b5585c319f72d83aacf0ec4d073d6be1d0823956"
_WEDGE_SOURCE_PATCH = "wedge6-row-sum-mass-20261207"

_REQUIREMENT_PREFIX = "# REA solver requirement "
_STARTER_SHA256 = "14c7a0005c437822b5837e2da9e5b6120d633131aa2223e4f48b60783fdc9099"
_ENGINE_SHA256 = "7da360219d105dacdaec637d934672a149fb231bfc7f18c1874ef80ef6514c05"
_SOURCE_PATCH = "d89afa395"


def _fail(message):
    raise PrepError("solver_profile_mismatch", message)


def _profile_requirement(profile_id=EXPERIMENTAL_PYRAMID_PROFILE_ID):
    if profile_id == EXPERIMENTAL_PYRAMID_PROFILE_ID:
        starter, engine, patch = _STARTER_SHA256, _ENGINE_SHA256, _SOURCE_PATCH
    elif profile_id == EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID:
        starter, engine, patch = _WEDGE_STARTER_SHA256, _WEDGE_ENGINE_SHA256, _WEDGE_SOURCE_PATCH
    else:
        _fail(f"검증된 실험 solver 프로필이 아닙니다: {profile_id}")
    return {"schema_version": 1, "profile_id": profile_id,
            "starter_sha256": starter, "engine_sha256": engine,
            "source_patch": patch, "material": "LAW1", "isolid": 17,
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
    if profile_id not in {EXPERIMENTAL_PYRAMID_PROFILE_ID, EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID}:
        _fail(f"검증된 실험 solver 프로필이 아닙니다: {profile_id}")
    if sys.platform != "linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        _fail("실험 solid solver는 Linux x86_64 배정도에서만 검증했습니다.")
    if type(processes) is not int or type(threads) is not int or processes != 1 or threads != 1:
        _fail("실험 solid solver는 1 프로세스·1 스레드만 지원합니다.")


def select_solver_profile(profile_id, starter_executable, engine_executable, *, processes=1, threads=1):
    _check_profile(profile_id, processes, threads)
    starter, starter_hash = executable_sha256(starter_executable)
    engine, engine_hash = executable_sha256(engine_executable)
    expected = _profile_requirement(profile_id)
    if (starter_hash, engine_hash) != (expected["starter_sha256"], expected["engine_sha256"]):
        _fail("선택한 Starter·Engine이 함께 검증한 실험 바이너리 쌍과 다릅니다. "
              "기존 배포본이나 다른 재빌드를 이 프로필로 실행할 수 없습니다.")
    return SolverSelection(profile_id, starter, engine, starter_hash, engine_hash)


def verify_solver_selection(selection, *, processes=1, threads=1):
    if isinstance(selection, dict):
        selection = SolverSelection.from_dict(selection)
    if not isinstance(selection, SolverSelection):
        _fail("실험 solid solver를 명시적으로 선택해야 합니다.")
    actual = select_solver_profile(selection.profile_id, selection.starter_executable,
                                   selection.engine_executable, processes=processes, threads=threads)
    if actual != selection:
        _fail("선택 후 solver 실행 파일 또는 해시 정보가 변경되었습니다.")
    return actual


def requirement_for_selection(selection):
    actual = verify_solver_selection(selection)
    return _profile_requirement(actual.profile_id)


def validate_requirement(requirement):
    if not isinstance(requirement, dict):
        _fail("모델의 solver 요구조건이 올바르지 않습니다.")
    expected = _profile_requirement(requirement.get("profile_id"))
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
    from ..radioss.deck import _text_lines
    from ..reconstruction.meshing_process import cancellable_iter, current_cancellation
    result = []
    for line in cancellable_iter(_text_lines(data.decode("latin1")), current_cancellation()):
        if line.lstrip().startswith(_REQUIREMENT_PREFIX.rstrip()):
            try:
                value = json.loads(line.lstrip()[len(_REQUIREMENT_PREFIX):])
            except (ValueError, TypeError) as exc:
                raise PrepError("solver_profile_mismatch", "모델의 solver 요구조건 주석을 읽을 수 없습니다.") from exc
            result.append(validate_requirement(value))
    return result


def validate_pyramid_profile_decks(contents):
    """Retain the original Pyramid-only physical contract for existing callers."""
    return _validate_structural_profile_decks(contents, profile_id=EXPERIMENTAL_PYRAMID_PROFILE_ID)


def validate_solver_profile_decks(contents, requirement):
    """Validate actual deck options against the explicit measured profile."""
    profile = validate_requirement(requirement)
    return _validate_structural_profile_decks(contents, profile_id=profile["profile_id"])


def _validate_structural_profile_decks(contents, *, profile_id):
    """Check actual snapshotted cards, including all resolved INCLUDE data.

    Accept the measured structural subset. Unknown physical cards are refused;
    an experimental label is never evidence that arbitrary RAD options work.
    """
    from ..radioss.deck import DeckResource
    from ..reconstruction.meshing_process import cancellable_iter, check_cancelled, current_cancellation
    cancel = current_cancellation()
    check_cancelled(cancel)
    contents = tuple(contents)
    decks = [DeckResource(data, name=name, is_include=True, cancel=cancel)
             for name, data in cancellable_iter(contents, cancel)]
    active_parts = active_properties = active_materials = None
    if profile_id == EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID:
        # Unused definitions do not contribute to the solved model. Preserve
        # the older Pyramid profile's all-definition contract; this profile
        # validates every physical cell and exactly its referenced definitions.
        active_parts, active_properties, active_materials = set(), set(), set()
        try:
            for deck in cancellable_iter(decks, cancel):
                for card in cancellable_iter(deck.cards, cancel):
                    key = card.keyword.upper().strip("/").split("/")
                    if key[0] in {"BRICK", "TETRA4"} and card.data:
                        active_parts.add(int(key[1]))
            for deck in cancellable_iter(decks, cancel):
                for card in cancellable_iter(deck.cards, cancel):
                    key = card.keyword.upper().strip("/").split("/")
                    if key[0] == "PART" and int(key[1]) in active_parts:
                        row = deck.lines[card.data[1]]
                        active_properties.add(int(row[:10]))
                        active_materials.add(int(row[10:20]))
        except (IndexError, ValueError) as exc:
            raise PrepError("solver_profile_mismatch", "실험 solid의 요소·파트 참조를 읽을 수 없습니다.") from exc
    materials, properties, parts, element_parts = {}, {}, {}, set()
    element_count = 0
    for (name, _), deck in cancellable_iter(zip(contents, decks), cancel):
        for card in cancellable_iter(deck.cards, cancel):
            key = card.keyword.upper().strip("/").split("/")
            family = key[0]
            # NODE and element blocks may contain millions of rows. Only
            # material/property/options require an indexed local row list.
            rows = ([deck.lines[i].rstrip("\r\n") for i in cancellable_iter(card.data, cancel)]
                    if family in {"MAT", "PROP", "PART", "DT"} else ())
            try:
                if family == "MAT":
                    if active_materials is not None and int(key[2]) not in active_materials:
                        continue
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
                    if active_properties is not None and int(key[2]) not in active_properties:
                        continue
                    if len(key) != 3 or key[1] not in {"SOLID", "TYPE14"}:
                        _fail(f"실험 프로필은 SOLID 속성만 지원합니다: {card.keyword}")
                    identifier = int(key[2])
                    integers = [int(rows[1][i:i+10].strip() or "0") for i in range(0,80,10)]
                    if integers != [17,4,0,0,0,0,1000,1]:
                        _fail("실험 solid는 Isolid17·Ismstr4·기본 구조 Lagrange 옵션만 지원합니다.")
                    if float(rows[1][80:].strip() or "0") != 0 or identifier in properties:
                        _fail("실험 SOLID의 추가 회전/질량 옵션 또는 중복 속성은 지원하지 않습니다.")
                    values = [float(line[i:i+20].strip() or "0") for line in rows[2:] for i in range(0,len(line),20)]
                    if (not all(map(math.isfinite, values)) or len(values) != 10 or
                            tuple(values[:2]) not in {(1.1,.05),(1e-12,1e-12)} or
                            values[2] != .1 or any(v != 0 for v in values[3:])):
                        _fail("실험 SOLID의 열·보정·추가 옵션은 검증하지 않았습니다.")
                    properties[identifier] = (17,4)
                elif family == "PART":
                    if active_parts is not None and int(key[1]) not in active_parts:
                        continue
                    identifier = int(key[1]); fields = [int(rows[1][i:i+10].strip() or "0") for i in range(0,len(rows[1]),10)]
                    if identifier in parts or len(fields)<2 or any(fields[2:]) or any(line.strip() for line in rows[2:]):
                        _fail("실험 PART의 추가 모델 옵션 또는 중복 ID는 지원하지 않습니다.")
                    parts[identifier] = tuple(fields[:2])
                elif family in {"BRICK", "TETRA4"}:
                    element_parts.add(int(key[1])); element_count += len(card.data)
                    count = 8 if family == "BRICK" else 4
                    for index in cancellable_iter(card.data, cancel):
                        row = deck.lines[index].rstrip("\r\n")
                        fields = [int(row[i:i+10]) for i in range(0,len(row),10) if row[i:i+10].strip()]
                        if len(fields) != count+1 or any(x <= 0 for x in fields):
                            _fail("실험 solid 연결에는 완전한 양의 절점 ID가 필요합니다.")
                        conn=fields[1:]
                        if len(set(conn)) != count:
                            if family != "BRICK":
                                _fail("실험 Tet4에는 서로 다른 네 절점이 필요합니다.")
                            if profile_id == EXPERIMENTAL_PYRAMID_PROFILE_ID:
                                if not (len(set(conn[:4])) == 4 and len(set(conn[4:])) == 1 and conn[4] not in conn[:4]):
                                    _fail("실험 BRICK은 Hex8 또는 명시적인 다섯 절점 Pyramid 매핑만 지원합니다.")
                            else:
                                from ..radioss.solid_wedge import solid_wedge_nodes_from_native
                                try:
                                    solid_wedge_nodes_from_native(conn)
                                except ValueError:
                                    _fail("실험 BRICK은 Hex8 또는 명시적인 여섯 절점 solid Wedge 매핑만 지원합니다.")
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
                    _fail(f"실험 solid에서 검증하지 않은 해석 옵션입니다: {card.keyword}")
            except (IndexError, ValueError) as exc:
                raise PrepError("solver_profile_mismatch", f"실험 solver 조건을 읽을 수 없습니다: {name}: {card.keyword}") from exc
    if not element_count or not element_parts <= parts.keys() or any(prop not in properties or mat not in materials for prop,mat in parts.values()):
        _fail("실험 solid의 재료·속성·파트 연결이 완전하지 않습니다.")
    check_cancelled(cancel)
    return {"profile_id": profile_id, "material_count":len(materials),
            "property_count":len(properties), "part_count":len(parts), "element_count":element_count,
            "scope":"structural-lagrange-small-deformation"}
