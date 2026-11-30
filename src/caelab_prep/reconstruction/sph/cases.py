"""Measured shot values from NASA/TM-20260001925, Table 1.

Spacing/elongation are model configuration values; no force validation claimed.
"""
SOURCE = 'https://ntrs.nasa.gov/citations/20260001925'
NASA_CASES = ({'id': '5-3332',
  'type': 'gelatin',
  'mass_kg': 1.819,
  'speed_mps': 310.9,
  'density_gcc': 0.926,
  'D0_mm': 106.7,
  'L0_mm': 237.5,
  'length_factor': 1.28,
  'spacing': '3'},
 {'id': '5-3333',
  'type': 'gelatin',
  'mass_kg': 1.82,
  'speed_mps': 310.3,
  'density_gcc': 0.954,
  'D0_mm': 106.7,
  'L0_mm': 231.1,
  'length_factor': 1.37,
  'spacing': '3'},
 {'id': '5-3334',
  'type': 'gelatin',
  'mass_kg': 1.818,
  'speed_mps': 311.9,
  'density_gcc': 0.953,
  'D0_mm': 106.7,
  'L0_mm': 231.1,
  'length_factor': 1.33,
  'spacing': '3'},
 {'id': '5-3374',
  'type': 'chicken',
  'mass_kg': 1.817,
  'speed_mps': 308.9,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3375',
  'type': 'chicken',
  'mass_kg': 1.82,
  'speed_mps': 309.0,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3376',
  'type': 'chicken',
  'mass_kg': 1.816,
  'speed_mps': 309.6,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3329',
  'type': 'gelatin',
  'mass_kg': 1.823,
  'speed_mps': 110.9,
  'density_gcc': 0.944,
  'D0_mm': 106.7,
  'L0_mm': 233.7,
  'length_factor': 1.23,
  'spacing': '3'},
 {'id': '5-3330',
  'type': 'gelatin',
  'mass_kg': 1.821,
  'speed_mps': 110.0,
  'density_gcc': 0.949,
  'D0_mm': 106.7,
  'L0_mm': 232.4,
  'length_factor': 1.26,
  'spacing': '3'},
 {'id': '5-3331',
  'type': 'gelatin',
  'mass_kg': 1.818,
  'speed_mps': 110.6,
  'density_gcc': 0.923,
  'D0_mm': 106.7,
  'L0_mm': 238.0,
  'length_factor': 1.25,
  'spacing': '3'},
 {'id': '5-3371',
  'type': 'chicken',
  'mass_kg': 1.817,
  'speed_mps': 109.8,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3372',
  'type': 'chicken',
  'mass_kg': 1.819,
  'speed_mps': 107.5,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3373',
  'type': 'chicken',
  'mass_kg': 1.816,
  'speed_mps': 110.3,
  'density_gcc': 0.95,
  'D0_mm': None,
  'L0_mm': 216.0,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3325',
  'type': 'gelatin',
  'mass_kg': 1.008,
  'speed_mps': 49.1,
  'density_gcc': 0.949,
  'D0_mm': 96.5,
  'L0_mm': 161.3,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3326',
  'type': 'gelatin',
  'mass_kg': 1.009,
  'speed_mps': 49.4,
  'density_gcc': 0.949,
  'D0_mm': 96.5,
  'L0_mm': 161.3,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3327',
  'type': 'gelatin',
  'mass_kg': 1.009,
  'speed_mps': 49.7,
  'density_gcc': 0.949,
  'D0_mm': 96.5,
  'L0_mm': 161.3,
  'length_factor': 1.0,
  'spacing': 'D/31'},
 {'id': '5-3328',
  'type': 'gelatin',
  'mass_kg': 1.006,
  'speed_mps': 49.1,
  'density_gcc': 0.947,
  'D0_mm': 96.5,
  'L0_mm': 161.3,
  'length_factor': 1.0,
  'spacing': 'D/31'})


def nasa_cloud(case_id):
    import math
    from .bird import case_geometry,case_points,bird_shape_volume
    from .model import make_cloud
    from .units import Units
    case=next((c for c in NASA_CASES if c['id']==case_id),None)
    if case is None:raise ValueError('Unknown NASA shot ID')
    _,_,diameter,length,spacing=case_geometry(case)
    cloud=make_cloud(case_points(case,1.),spacing,'cubic',Units(),density_kg_m3=case['density_gcc']*1000,
        mass_kg=case['mass_kg'],geometric_volume=bird_shape_volume(diameter,length),velocity_m_s=(0,0,-case['speed_mps']),
        metadata={'material':'bird','nasa_case':case_id,'source':SOURCE,'length_factor':case['length_factor'],
                  'wall_half':math.sqrt(math.pi/4)*304.8/2,'end_time_ms':1.5 if case['speed_mps']>200 else 3.,
                  'history_interval_ms':.001,'solver_validation':'not performed'})
    return cloud


def write_nasa_decks(directory,case_id,version=2024):
    """Write independent Starter/Engine files with the shot's rigid-wall setup."""
    from pathlib import Path
    from .export import build_cards,allocate,block,r
    cloud=nasa_cloud(case_id);directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    name='nasa_'+case_id.replace('-','_')
    class IDs:
        def reserve(self,namespace,count=1):return list(range(1,count+1))
    ids=allocate(IDs(),len(cloud.points))
    cards=build_cards(cloud,ids,name=name,version=version,material='bird',wall_half=cloud.metadata['wall_half'])
    units=''.join(f'{s:>20}' for s in ('kg','mm','ms'))
    starter=block('/BEGIN',name,f'{version:10d}{0:10d}',units,units)+''.join(cards)+'/END\n'
    engine=block(f'/RUN/{name}/1',r(cloud.metadata['end_time_ms']))+block('/TFILE/0',r(.001))+'/PRINT/-1000\n'
    from .export import _atomic_text
    paths=(directory/(name+'_0000.rad'),directory/(name+'_0001.rad'))
    for path,text in zip(paths,(starter,engine)):_atomic_text(path,text)
    return paths
