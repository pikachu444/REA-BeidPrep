"""Typed plot windows and nearest *recorded* sample queries."""
import re
import numpy as np
from .contracts import ResultError

_FLOAT=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
_RANGE=re.compile(r'^\s*('+_FLOAT+r')\s*(?:[–,\-]|\s+|to)\s*('+_FLOAT+r')\s*$')


def parse_range(text):
    if not isinstance(text,str):raise ResultError('RANGE','range must be text')
    if not text.strip() or text.strip().casefold()=='auto':return None
    match=_RANGE.fullmatch(text.replace('−','-'))
    if match is None:raise ResultError('RANGE','enter two numbers, for example 0 – 20; blank means automatic')
    low,high=(float(v.replace('D','E').replace('d','e')) for v in match.groups())
    if not np.isfinite([low,high]).all() or low>=high:raise ResultError('RANGE','the first finite number must be smaller than the second')
    return low,high


def fit_visible_y(lines,x_range,*,log=False):
    minimum=np.inf;maximum=-np.inf
    for x,y in lines:
        x=np.asarray(x,float);y=np.asarray(y,float)
        if x.shape!=y.shape or x.ndim!=1:raise ResultError('SHAPE','one x coordinate per recorded y value is required')
        mask=np.isfinite(x)&np.isfinite(y)&(x>=x_range[0])&(x<=x_range[1])
        if mask.any():minimum=min(minimum,float(y[mask].min()));maximum=max(maximum,float(y[mask].max()))
    if not np.isfinite([minimum,maximum]).all():raise ResultError('COVERAGE','no recorded curve points lie inside the current x range')
    if log:
        if minimum<=0:raise ResultError('LOG_AXIS','visible values must be positive for a logarithmic axis')
        a,b=np.log10([minimum,maximum]);pad=.05*((b-a) or 1.)
        with np.errstate(over='ignore',under='ignore'):bounds=np.power(10.,[a-pad,b+pad])
    else:
        # Preserve the original 5% linear padding and constant-value fallback.
        with np.errstate(over='ignore'):span=np.float64(maximum)-np.float64(minimum);pad=.05*(span or abs(maximum) or 1.);bounds=np.array([minimum-pad,maximum+pad])
    if not np.isfinite(bounds).all() or bounds[0]>=bounds[1] or (log and bounds[0]<=0):raise ResultError('PRECISION','fitted plot limits exceed the numeric range')
    return tuple(map(float,bounds))


def nearest_recorded(lines,position,transform,*,pixel_ratio=1.,radius=15.):
    position=np.asarray(position,float)
    if position.shape!=(2,) or not np.isfinite(position).all() or not np.isfinite([pixel_ratio,radius]).all() or pixel_ratio<=0 or radius<=0:raise ResultError('PROBE','finite plot position and positive pixel radius are required')
    best=None
    for key,x,y in lines:
        x=np.asarray(x,float);y=np.asarray(y,float)
        if x.shape!=y.shape or x.ndim!=1:raise ResultError('SHAPE','recorded plot samples must have matching coordinates')
        if not len(x):continue
        pixels=np.asarray(transform(np.column_stack((x,y))),float)
        if pixels.shape!=(len(x),2):raise ResultError('PROBE','plot transform returned invalid display coordinates')
        finite=np.isfinite(pixels).all(axis=1)&np.isfinite(x)&np.isfinite(y)
        if not finite.any():continue
        rows=np.flatnonzero(finite)
        with np.errstate(over='ignore',invalid='ignore'):distance=np.hypot(pixels[rows,0]-position[0],pixels[rows,1]-position[1])
        index=int(np.argmin(distance));row=int(rows[index]);value=float(distance[index])
        if best is None or value<best['distance']:best={'key':key,'sample':row,'x':float(x[row]),'y':float(y[row]),'distance':value}
    return best if best is not None and best['distance']<=radius*pixel_ratio else None
