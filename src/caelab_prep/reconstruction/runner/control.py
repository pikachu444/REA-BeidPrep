"""Read the Engine's observed control response, retaining engineering metrics."""
import math
import re


_NUMBER=r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][-+]?\d+)?"


def parse_engine_control(text):
    if "CURRENT STATE:" not in text:return None
    fields={"cycle":r"CYCLE","time":r"TIME","time_step":r"TIME STEP",
            "energy_error_percent":r"ENERGY ERROR","internal_energy":r"INTERNAL ENERGY",
            "kinetic_energy":r"KINETIC ENERGY","rotational_kinetic_energy":r"ROT\. KIN\. ENERGY",
            "external_work":r"EXTERNAL WORK","relative_mass_error":r"MASS\.ERR \(M-M0\)/M0",
            "elapsed_seconds":r"CURRENT ELAPSED TIME","remaining_seconds":r"REMAINING TIME ESTIMATE"}
    result={}
    for key,label in fields.items():
        matches=re.findall(r"(?im)^\s*"+label+r"\s*=\s*("+_NUMBER+r")",text)
        if not matches:continue
        value=float(matches[-1].replace("D","E").replace("d","e"))
        if math.isfinite(value):result[key]=int(value) if key=="cycle" and value.is_integer() else value
    limit=re.findall(r"(?im)^\s*TIME STEP\s*=\s*"+_NUMBER+r"\s*([A-Za-z_]+)\s+(\d+)",text)
    if limit:result.update(time_step_limiter=limit[-1][0],time_step_entity=int(limit[-1][1]))
    if not {"cycle","time"}<=result.keys():return None
    result["reported_actions"]=[line.strip() for line in text.splitlines() if re.match(r"\s*(?:RUN (?:STOP|KILL)|WRITE NEXT)",line)]
    return result
