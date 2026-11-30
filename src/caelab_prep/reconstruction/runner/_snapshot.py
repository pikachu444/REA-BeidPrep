"""Input snapshot reused from the user's Workbench a049bb64455ca598da29106acdba090c2c854c55.
The replica extends that snapshot with explicit Engine sequences and partitioned
restart inputs. INCLUDE paths remain cwd-relative. No BeidPrep source is included.
"""
from __future__ import annotations
import hashlib
import re
from pathlib import Path, PurePosixPath

def fingerprint(path: str | Path) -> dict | None:
    try:
        stat = Path(path).stat()
        return {key: getattr(stat, key) for key in ("st_size", "st_mtime_ns", "st_ctime_ns", "st_ino", "st_dev")}
    except OSError:
        return None



class _RadIncludePathError(ValueError):
    pass


def engine_restart_letter(data,name,number):
    """Read an optional native restart set identifier without rewriting /RUN."""
    cards=re.findall(br"(?im)^[ \t]*/RUN/([^/\r\n]+)/([0-9]+)(?:/([A-Z]))?/?[ \t]*$",data)
    if len(cards)!=1 or cards[0][0]!=name.encode("utf-8") or int(cards[0][1])!=number:
        raise ValueError(f"파일명과 같은 /RUN/{name}/{number} 한 개가 필요합니다.")
    return cards[0][2].decode("ascii").upper() or None


def restart_filename(name,number,partition,letter=None):
    return f"{name}_{number:04d}_{partition:04d}"+(f"_{letter}" if letter else "")+".rst"


def _rad_includes(data: bytes, path: Path, *, included=False):
    """Radioss INCLUDE names are relative to the solver cwd, never the parent deck."""
    lines = data.splitlines()
    for index, line in enumerate(lines):
        if not included and re.match(br"\s*/end(?:/engine)?(?:\s|$)", line, re.I):
            break
        if included and re.match(br"\s*#enddata\b", line, re.I):
            break
        match = re.match(br"\s*#include\b(.*)$", line, re.I)
        if not match:
            continue
        token = match.group(1).strip()
        if not token:
            cursor = index + 1
            while cursor < len(lines) and (not lines[cursor].strip() or lines[cursor].lstrip().startswith(b"#")):
                if re.match(br"\s*#enddata\b", lines[cursor], re.I):
                    break
                cursor += 1
            token = lines[cursor].strip() if cursor < len(lines) else b""
        if len(line) > 500 or not token or any(c in token for c in (b" ", b"\t", b"'", b'"', b"\\", b"\x00")):
            error = _RadIncludePathError if b"\\" in token else ValueError
            raise error(f"{path}:{index + 1}: 공백/따옴표/역슬래시 없는 상대 INCLUDE 경로가 필요합니다.")
        try:
            name = token.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{path}:{index + 1}: INCLUDE 경로가 UTF-8이 아닙니다.") from exc
        relative = PurePosixPath(name)
        if not relative.parts or relative.is_absolute() or ".." in relative.parts or ":" in name:
            raise _RadIncludePathError(f"{path}:{index + 1}: 실행 폴더 안의 상대 INCLUDE만 지원합니다: {name}")
        if relative.parts[0].casefold() in {".source", "results", "job.json", "job.log", "run.json", "starter.log", "engine.log", ".start-solver"}:
            raise ValueError(f"{path}:{index + 1}: 실행 기록과 충돌하는 INCLUDE입니다: {name}")
        yield name, index + 1


def snapshot_radioss_input(input_path: str | Path, run_dir: Path, check_cancelled=lambda: None,
                          *, engine_inputs=(), restart_from=None, processes=1) -> dict:
    """Snapshot explicit fresh/continuation stages without rewriting source bytes."""
    root = Path(input_path).resolve()
    match = re.fullmatch(r"([^/\\\r\n\x00]+)_(\d{4})\.rad", root.name, re.I)
    if not match:
        raise ValueError("Radioss 입력은 <runname>_<4자리 run 번호>.rad 파일이어야 합니다.")
    name, first_number = match.group(1),int(match.group(2))
    if first_number==0 and restart_from is not None:raise ValueError("재시작 폴더는 Engine 덱을 직접 실행할 때 선택하세요.")
    selected_engines=[Path(p).absolute() for p in engine_inputs] if engine_inputs else [root.with_name(name+"_0001.rad") if first_number==0 else root]
    if any(path.resolve()!=path for path in selected_engines):raise ValueError("Engine 입력의 symlink 별칭은 허용하지 않습니다.")
    engines=selected_engines
    stages=[]
    for engine in engines:
        parsed=re.fullmatch(re.escape(name)+r"_(\d{4})\.rad",engine.name,re.I)
        if not parsed or int(parsed.group(1))<1:raise ValueError("Engine 덱의 run 이름과 번호를 확인하세요.")
        stages.append({"input":engine.name,"run_number":int(parsed.group(1))})
    numbers=[s["run_number"] for s in stages]
    expected_start=1 if first_number==0 else first_number
    if numbers!=list(range(expected_start,expected_start+len(numbers))):raise ValueError("Engine 덱은 선택 입력부터 연속된 run 번호 순서여야 합니다.")
    if first_number and engines[0]!=root:raise ValueError("재시작의 첫 Engine은 선택 입력과 같아야 합니다.")
    base = root.parent
    files, calls, case_names, visited_contexts = {}, [], set(), set()

    def visit(path):
        # Iterative DFS keeps cycle detection and postorder call records without
        # an arbitrary include-depth cap or Python's recursion limit.
        active = set()
        pending = [('visit', path, False)]
        while pending:
            check_cancelled()
            operation, value, included = pending.pop()
            if operation == 'leave': active.remove(value); continue
            if operation == 'call': calls.append(value); continue
            path = value
            if path in active: raise ValueError(f"순환 INCLUDE입니다: {path}")
            if not path.is_relative_to(base):
                raise ValueError(f"INCLUDE가 입력 묶음 밖을 가리킵니다: {path}")
            context = (path, included)
            if context in visited_contexts: continue
            if path in files:
                data = files[path]['data']
            else:
                before = fingerprint(path)
                if before is None or not path.is_file():
                    raise ValueError(f"Starter/Engine/INCLUDE 파일이 없습니다: {path}")
                data = path.read_bytes()
                if fingerprint(path) != before:
                    raise ValueError(f"수집 중 원본이 변경되었습니다: {path}")
                relative = path.relative_to(base).as_posix()
                if relative.casefold() in case_names:
                    raise ValueError(f"대소문자만 다른 입력 파일 경로입니다: {relative}")
                case_names.add(relative.casefold())
                files[path] = {"data": data, "stat": before, "execution_path": relative,
                               "source_copy": f".source/{len(files):06d}.rad", "sha": hashlib.sha256(data).hexdigest()}
            visited_contexts.add(context)
            active.add(path)
            pending.append(('leave', path, None))
            for token, line in reversed(list(_rad_includes(data, path, included=included))):
                unresolved = base / token
                target = unresolved.resolve()
                if target != unresolved.absolute():
                    raise ValueError(f"INCLUDE symlink 별칭은 실행 사본에 보존할 수 없습니다: {token}")
                call = {"parent_path": str(path), "source_path": str(target), "line": line,
                        "execution_target": token, "depth": len(active)}
                pending.append(('call', call, None))
                pending.append(('visit', target, True))

    visit(root)
    for engine,stage in zip(engines,stages):
        visit(engine)
        stage["restart_letter"]=engine_restart_letter(files[engine]["data"],name,stage["run_number"])
    from .paths import ensure_snapshot_paths
    ensure_snapshot_paths(item['execution_path'] for item in files.values())
    owned_outputs={f'{name}.results.vtkhdf'.casefold(),f'{name}.results-cache.log'.casefold(),
                   *(f"engine-{stage['run_number']:04d}.log" for stage in stages)}
    if any(item['execution_path'].casefold() in owned_outputs for item in files.values()):
        raise ValueError('An input path collides with this run\'s result cache or Engine log.')
    manifest = []
    for path, item in files.items():
        check_cancelled()
        for relative in (item["source_copy"], item["execution_path"]):
            target = run_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item["data"])
        manifest.append({"source_path": str(path), "source_copy": item["source_copy"],
                         "execution_path": item["execution_path"], "stat": item["stat"],
                         "original_sha256": item["sha"], "execution_sha256": item["sha"]})
    for path, item in files.items():
        check_cancelled()
        if fingerprint(path) != item["stat"] or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha"]:
            raise ValueError(f"수집 중 원본이 변경되었습니다: {path}")
    restart_inputs=[]
    if first_number:
        directory=Path(restart_from).resolve() if restart_from else base
        for partition in range(1,processes+1):
            filename=restart_filename(name,first_number-1,partition,stages[0]["restart_letter"]);path=directory/filename
            if path.resolve()!=path.absolute():raise ValueError("재시작 파일의 symlink 별칭은 허용하지 않습니다.")
            before=fingerprint(path)
            if before is None or not path.is_file() or not path.stat().st_size:raise ValueError(f"필요한 재시작 partition이 없습니다: {path}")
            check_cancelled();source_copy=f".source/{len(manifest):06d}.rst";digest=hashlib.sha256()
            with path.open("rb") as original,(run_dir/source_copy).open("wb") as saved,(run_dir/filename).open("wb") as execution:
                for block in iter(lambda:original.read(1024*1024),b""):
                    check_cancelled();digest.update(block);saved.write(block);execution.write(block)
            if fingerprint(path)!=before:raise ValueError(f"수집 중 재시작 파일이 변경되었습니다: {path}")
            manifest.append({"source_path":str(path),"source_copy":source_copy,"execution_path":filename,"stat":before,
                             "original_sha256":digest.hexdigest(),"execution_sha256":digest.hexdigest(),"role":"restart"})
            restart_inputs.append(filename)
    return {"input_path": str(root), "solver_cwd": str(base), "input_revision": files[root]["sha"],
            "files": manifest, "includes": calls, "execution_input": root.name if first_number==0 else None,
            "engine_input": engines[0].name,"engine_files":stages,"restart_inputs":restart_inputs,"run_name": name}
