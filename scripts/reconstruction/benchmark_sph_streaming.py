"""Replay independent SPH cases exceeding the former candidate-count cap."""
from __future__ import annotations
import argparse
import gc
import hashlib
import json
from pathlib import Path
import sys
import time
import tracemalloc

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from caelab_prep.reconstruction.sph import geometry,bird


def measure(name,candidates,generate):
    gc.collect();tracemalloc.start();start=time.perf_counter()
    points=generate();seconds=time.perf_counter()-start
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    return {'case':name,'candidates':candidates,'particles':len(points),
            'seconds':seconds,'traced_peak_bytes':peak,'output_bytes':points.nbytes,
            'points_sha256':hashlib.sha256(memoryview(points)).hexdigest()}


def run():
    return {'scope':'One run per independent geometry on a shared host; no original application performance claim.',
            'temporary_block_points':geometry.BLOCK_POINTS,
            'cases':[
                measure('cubic_lattice',129**3,lambda:geometry.lattice([0]*3,[126]*3,1)),
                measure('sphere',131**3,lambda:geometry.sphere([0]*3,64,1)[0]),
                measure('projectile',128**2*129,lambda:bird.validated_particles(128,128,1)),
            ]}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.write_text(json.dumps(run(),indent=2)+'\n')
    print(args.output)
