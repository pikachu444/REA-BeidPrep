"""Incremental strict JSON input and exclusive recipe output.

Parsing retains the decoded recipe, not an additional whole input string.
The hash is computed from the very bytes supplied to the parser. Archive
payloads remain immutable in-memory bytes; that separate allocation is checked
against current memory before reading, without a recipe-size ceiling.
"""
from decimal import Decimal
import hashlib
import io
import json
import math
import os
from pathlib import Path

import ijson

from ..cae_core.errors import PrepError
from .storage import require_disk, require_memory


class _HashingReader:
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size):
        # ijson consumes bounded buffers; never request the whole source.
        raw = self.stream.read(size)
        self.digest.update(raw)
        return raw


def load_json_stream(stream):
    reader = _HashingReader(stream)
    stack, keys, root = [], [], []

    def attach(value):
        if not stack:
            if root:
                raise ValueError('Expected one JSON value')
            root.append(value)
        elif isinstance(stack[-1], list):
            stack[-1].append(value)
        else:
            stack[-1][keys[-1]] = value

    try:
        for event, value in ijson.basic_parse(reader, use_float=False):
            if event in ('start_map', 'start_array'):
                container = {} if event == 'start_map' else []
                attach(container)
                stack.append(container)
                keys.append(None)
            elif event in ('end_map', 'end_array'):
                stack.pop()
                keys.pop()
            elif event == 'map_key':
                if value in stack[-1]:
                    raise ValueError('Repeated JSON field: ' + value)
                keys[-1] = value
            else:
                if isinstance(value, Decimal):
                    value = float(value)
                    if not math.isfinite(value):
                        raise ValueError('Nonfinite JSON number')
                attach(value)
    except ijson.JSONError as exc:
        raise ValueError('Invalid recipe JSON: ' + str(exc)) from exc
    if not root or stack:
        raise ValueError('Invalid recipe JSON: incomplete value')
    return root[0], reader.digest.hexdigest()


def load_json_bytes(raw):
    return load_json_stream(io.BytesIO(raw))[0]


def read_json(path):
    path = Path(path)
    with path.open('rb') as stream:
        before = os.fstat(stream.fileno())
        value, digest = load_json_stream(stream)
        after = os.fstat(stream.fileno())
    current = path.stat()
    identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    if identity(before) != identity(after) or identity(after) != identity(current):
        raise PrepError('candidate_changed', 'The recipe changed while it was being read.')
    return value, digest


def read_archive_payload(path):
    path = Path(path)
    require_memory(path.stat().st_size, label='Archived recipe bytes')
    with path.open('rb') as stream:
        return stream.read()


def write_json_exclusive(path, value):
    target = Path(path)
    encoder = json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False)
    size = 1 + sum(len(chunk.encode('utf8')) for chunk in encoder.iterencode(value))
    require_disk(target.parent, size, label='Recipe JSON')
    # Opening is outside try: an existing file must never be removed on failure.
    stream = target.open('x', encoding='utf8', newline='\n')
    created = os.fstat(stream.fileno())
    try:
        with stream:
            for chunk in encoder.iterencode(value):
                stream.write(chunk)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        # Another process may have replaced this path while our descriptor was
        # open. Clean up only our own partial file, never its replacement.
        try:
            current = target.lstat()
            if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                target.unlink()
        except FileNotFoundError:
            pass
        raise


def preflight_generation(admission, output_dir=None):
    """Check the unavoidable numeric working set, not a product count limit.

    Gmsh and the Python DTO/inventory add overhead beyond this lower bound.
    Their allocations can still fail if memory pressure changes mid-operation.
    The full validation and SDK child remain cancellable.
    """
    nodes = admission['expected_active_nodes']
    elements = admission['expected_elements']
    arity = 4 if admission['dimension'] == 2 else 8
    minimum = nodes * (3 * 8 + 8) + elements * (arity * 8 + 8)
    result = require_memory(minimum, label='Structured mesh numeric arrays')
    if output_dir is not None:
        require_disk(output_dir, minimum, label='Structured mesh numeric output')
    return {**result, 'nodes': nodes, 'elements': elements}
