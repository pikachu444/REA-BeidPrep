"""Explicit CAD body/face to native part bindings, persisted as model comments."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import os
import tempfile

PREFIX = '# CAELAB_CAD_BODY '


def _source_paths(bindings):
    paths = set()
    for binding in bindings:
        if binding is None:
            continue
        for key in ('shape_path', 'source_original_path'):
            value = binding.get(key)
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f'Invalid CAD source path: {key}.')
                paths.add(str(Path(value).expanduser().resolve()))
    return paths


@contextmanager
def protect_cad_sources(session, bindings):
    """Protect committed inputs before observers can save; roll back on failure.

    As for generated-solid adoption, protection survives Undo and is persisted
    by the session's project manifest for the lifetime of the document.
    """
    paths = _source_paths(bindings)
    previous = session._source_paths
    session._source_paths = previous | paths
    try:
        yield
    except Exception:
        session._source_paths = previous
        raise


def validate_binding(binding, *, check_file=False):
    if not isinstance(binding, dict):
        raise ValueError('A CAD binding must be a mapping.')
    for key in ('body_id', 'shape_path', 'shape_sha256', 'length_unit'):
        if not isinstance(binding.get(key), str) or not binding[key]:
            raise ValueError(f'Missing CAD binding field: {key}.')
    if not re.fullmatch(r'[a-f0-9]{64}', binding['shape_sha256']):
        raise ValueError('Invalid CAD source SHA256.')
    if type(binding.get('native_part_id')) is not int or binding['native_part_id'] < 1:
        raise ValueError('A positive native part ID is required.')
    if 'face_ids' in binding and (not isinstance(binding['face_ids'], list) or
            any(type(i) is not int or i < 0 for i in binding['face_ids'])):
        raise ValueError('CAD face IDs must be zero-based nonnegative integers.')
    if 'ownership' in binding:
        if binding['ownership']!='occt-topology':raise ValueError('Unknown CAD body ownership method.')
        owners=binding.get('body_ids');by_face=binding.get('face_body_ids')
        if (not isinstance(owners,list) or not owners or len(set(owners))!=len(owners) or
                any(not isinstance(value,str) or not re.fullmatch(r'(?:solid|shell|face):\d+',value) for value in owners)):
            raise ValueError('CAD body ownership requires unique native topology identities.')
        if not isinstance(by_face,dict) or set(by_face)!={str(face) for face in binding.get('face_ids',[])}:
            raise ValueError('CAD ownership must cover every bound face.')
        if any(not isinstance(values,list) or not values or len(values)!=len(set(values)) or
               any(value not in owners for value in values) for values in by_face.values()):
            raise ValueError('Invalid per-face CAD body ownership.')
        if {value for values in by_face.values() for value in values}!=set(owners):
            raise ValueError('CAD body ownership does not match the bound faces.')
        expected=owners[0] if len(owners)==1 else 'multiple'
        if binding['body_id']!=expected:raise ValueError('CAD body identity disagrees with topology ownership.')
    if check_file:
        path = Path(binding['shape_path']).expanduser()
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for data in iter(lambda: stream.read(1024*1024), b''):
                digest.update(data)
        if digest.hexdigest() != binding['shape_sha256']:
            raise ValueError('The mapped CAD source has changed.')
    return binding


def encode_binding(binding):
    validate_binding(binding)
    # ASCII JSON keeps native deck encodings unchanged, including Unicode paths.
    return PREFIX + json.dumps(binding, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def _recorded_bindings(session):
    """Read all native binding records atomically, without extracting assets."""
    result = []
    for resource in session._deck_resources():
        for card in resource.cards:
            if not card.keyword.upper().startswith('/PART/'):
                continue
            part_id = int(card.keyword.split('/')[2])
            for line in resource.lines[card.start:card.stop]:
                if line.startswith(PREFIX):
                    value = validate_binding(json.loads(line[len(PREFIX):]))
                    if value['native_part_id'] != part_id:
                        raise ValueError('CAD binding does not match its containing PART.')
                    result.append(dict(value, resource_id=resource.id))
    return result


def recorded_source_paths(session):
    """Protection metadata for legacy projects, with no CAD reads or writes."""
    return _source_paths(_recorded_bindings(session))


def model_bindings(session, *, check_files=False):
    recorded = _recorded_bindings(session)
    result = []
    for value in recorded:
        if not Path(value['shape_path']).is_file():
            from ..application.feature_archives import load_feature
            snapshot=load_feature(session,'cad-mesh-sources')
            record=(snapshot or {}).get('data',{}).get('sources',{}).get(value['shape_sha256'])
            if record:
                raw=snapshot['files'][record['asset']]
                if hashlib.sha256(raw).hexdigest()!=value['shape_sha256']:
                    raise ValueError('Archived CAD source hash does not match its binding.')
                suffix=Path(record['asset']).suffix
                if suffix not in {'.step','.stp','.iges','.igs','.brep','.brp'}:
                    raise ValueError('Archived CAD source format is unsupported.')
                from ..product_identity import temporary_directory
                folder=temporary_directory('cad-sources',session.document.id)
                folder.mkdir(parents=True,exist_ok=True);destination=folder/(value['shape_sha256']+suffix)
                fd,temporary=tempfile.mkstemp(prefix='.cad-',dir=folder)
                try:
                    with os.fdopen(fd,'wb') as stream:stream.write(raw)
                    os.replace(temporary,destination)
                finally:
                    if os.path.exists(temporary):os.unlink(temporary)
                value=dict(value,shape_path=str(destination))
        validate_binding(value,check_file=check_files)
        result.append(value)
    # Upgrade old projects whose source_paths manifest omitted CAD bindings,
    # including existing external files and previously extracted cached assets.
    # Publish only after every binding has passed validation, so a later invalid
    # record cannot leave a partially registered protection set.
    session._source_paths = session._source_paths | _source_paths((*recorded, *result))
    return result
