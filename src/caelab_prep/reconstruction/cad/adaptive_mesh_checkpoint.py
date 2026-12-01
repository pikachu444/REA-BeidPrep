"""Atomic, non-executable checkpoints of adaptive mesh and interpolation work."""
from pathlib import Path
import json

import numpy as np


class AdaptiveMeshCheckpoint:
    maps = ('edge_errors', 'triangle_errors', 'patches', 'root_cache', 'boundary_errors')

    @classmethod
    def save(cls, mesher, path, fingerprint, *, auxiliary=None):
        if not hasattr(mesher, 'checkpoint_state'):
            return False
        iteration, triangles = mesher.checkpoint_state
        path = Path(path)
        arrays = dict(schema=np.array(1), fingerprint=np.array(json.dumps(fingerprint, sort_keys=True)),
                      uv=np.array(mesher.uv), xyz=np.array(mesher.xyz), thickness=np.array(mesher.thickness),
                      triangles=np.array(triangles, dtype=np.int64),
                      iteration=np.array(iteration),
                      history=np.array(json.dumps(mesher.history)),
                      auxiliary=np.array(json.dumps(auxiliary or {})),
                      audit=np.array(json.dumps([[list(map(int, key)), value] for key, value in getattr(mesher, 'audit_records', {}).items()])))
        for name in cls.maps:
            values = getattr(mesher, name, {})
            arrays[name+'_keys'] = np.array(list(values))
            arrays[name+'_values'] = np.array(list(values.values()))
        try:
            cls._validated_state(mesher, arrays, fingerprint)
        except (ValueError, TypeError, KeyError):
            # SIGINT can interrupt a vertex append between its three arrays.
            # Preserve the last complete checkpoint instead of replacing it.
            return False
        temporary = path.with_name(path.name+'.next.npz')
        np.savez_compressed(temporary, **arrays)
        temporary.replace(path)
        return True

    @classmethod
    def _validated_state(cls, mesher, data, fingerprint):
        if int(data['schema']) != 1 or json.loads(str(data['fingerprint'])) != fingerprint:
            raise ValueError('Adaptive checkpoint does not match the source, algorithm and options')
        uv, xyz, thickness, triangles = (data[key] for key in ('uv', 'xyz', 'thickness', 'triangles'))
        count = len(uv)
        if (uv.shape != (count, 2) or xyz.shape != (count, 3) or thickness.shape != (count,)
                or not np.isfinite(uv).all() or not np.isfinite(xyz).all()
                or not np.isfinite(thickness).all() or np.any(thickness <= 0)
                or np.any(uv < 0) or np.any(uv > 1)
                or triangles.ndim != 2 or triangles.shape[1] != 3
                or not np.issubdtype(triangles.dtype, np.integer) or not len(triangles)
                or triangles.min() < 0 or triangles.max() >= count):
            raise ValueError('Adaptive checkpoint contains invalid mesh arrays')
        maps = {}
        layouts = {'edge_errors': (2, ()), 'triangle_errors': (3, ()),
                   'patches': (3, (10, 3)), 'root_cache': (2, (3,)),
                   'boundary_errors': (2, ())}
        for name in cls.maps:
            keys, values = data[name+'_keys'], data[name+'_values']
            if len(keys) != len(values):
                raise ValueError('Adaptive checkpoint cache lengths differ')
            if len(keys):
                arity, value_shape = layouts[name]
                if keys.shape != (len(keys), arity) or values.shape != (len(keys), *value_shape):
                    raise ValueError('Adaptive checkpoint cache has an invalid shape')
                if name == 'root_cache':
                    valid_keys = np.isfinite(keys).all() and np.all((keys >= 0) & (keys <= 1))
                else:
                    valid_keys = (np.issubdtype(keys.dtype, np.integer)
                                  and keys.min() >= 0 and keys.max() < count)
                if not valid_keys or len(set(map(tuple, keys))) != len(keys):
                    raise ValueError('Adaptive checkpoint cache has invalid keys')
                if name.endswith('_errors'):
                    valid_values = not np.isnan(values).any() and np.all(values >= 0)
                else:
                    valid_values = np.isfinite(values).all()
                if not valid_values:
                    raise ValueError('Adaptive checkpoint cache has invalid values')
            maps[name] = {tuple(key): value.copy() for key, value in zip(keys, values)}
        history, audit = json.loads(str(data['history'])), json.loads(str(data['audit']))
        auxiliary = json.loads(str(data['auxiliary']))
        iteration = int(data['iteration'])
        if iteration < 0 or any(record['round'] > iteration for record in history):
            raise ValueError('Adaptive checkpoint has an invalid refinement history')
        for triangle in maps['triangle_errors']:
            if any(edge not in maps['edge_errors'] for edge in mesher.edges(triangle)):
                raise ValueError('Adaptive checkpoint is missing an audited edge')
            if hasattr(mesher, 'patches') and triangle not in maps['patches']:
                raise ValueError('Adaptive checkpoint is missing an audited patch')
        return uv, xyz, thickness, triangles, maps, history, audit, iteration, auxiliary

    @classmethod
    def restore(cls, mesher, path, fingerprint):
        with np.load(path, allow_pickle=False) as saved:
            data = {key: saved[key].copy() for key in saved.files}
        uv, xyz, thickness, triangles, maps, history, audit, iteration, auxiliary = cls._validated_state(
            mesher, data, fingerprint)
        # Do not mutate the target until identity and array checks have passed.
        mesher.uv, mesher.xyz, mesher.thickness = list(uv), list(xyz), list(map(float, thickness))
        mesher.vertices = {tuple(value): index for index, value in enumerate(uv)}
        for name, values in maps.items():
            if hasattr(mesher, name):
                setattr(mesher, name, values)
        if hasattr(mesher, 'audit_records'):
            mesher.audit_records = {tuple(key): value for key, value in audit}
        mesher.restored_state = dict(triangles=[tuple(row) for row in triangles],
                                     history=history, iteration=iteration)
        return auxiliary
