"""Independent MAT/PROP replacement drafts with explicit quantity decisions.

The rules below describe public solver input quantities. Matching spelling,
array offsets, dimensions, or element class alone never establishes a carry.
No vendor implementation or transfer table is loaded by this module.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping

from .document import CardDocument, create_card
from .model import CardError
from .registry import CardRegistry


_PUBLIC = "https://github.com/OpenCourant/OpenCourant/blob/b86362f3e70a24fd6bc0d7b0cfdfaf8dd810d592/starter/source/"


@dataclass(frozen=True)
class FieldDecision:
    source_path: str | None
    target_path: str | None
    value: Any
    quantity: str | None
    reason: str
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class TypeChangeDraft:
    candidate: CardDocument
    source_keyword: str
    target_keyword: str
    carried: tuple[FieldDecision, ...]
    dropped: tuple[FieldDecision, ...]
    new_fields: tuple[FieldDecision, ...]
    warnings: tuple[str, ...]
    source_element_class: str | None
    target_element_class: str | None
    mapping_status: str


@dataclass(frozen=True)
class _Quantity:
    key: str
    label: str
    zero: str = "literal zero"
    source: str = ""


def card_family(keyword):
    match = re.match(r"^/(MAT|PROP)/", str(keyword).upper())
    if match is None:
        raise CardError("Type replacement requires a material or property card.")
    return match.group(1)


def type_choices(source: CardDocument, registry=None):
    """Every registered type in the same family at this declared version."""
    registry = registry or CardRegistry.builtin()
    family = card_family(source.schema.keyword)
    result = []
    for keyword in registry.keywords():
        if not keyword.startswith('/' + family + '/'):
            continue
        try:
            registry.get(keyword, source.version)
        except CardError:
            continue
        result.append(keyword)
    return tuple(sorted(result, key=lambda value: (value != source.schema.keyword, value)))


_PROPERTY_CLASSES = {
    0: "shell", 1: "shell", 9: "shell", 11: "shell", 17: "shell",
    19: "shell", 14: "solid", 20: "solid", 3: "beam", 18: "beam",
    2: "truss", 4: "spring", 8: "spring", 13: "spring", 25: "spring",
    32: "spring", 44: "spring", 45: "spring", 46: "spring", 34: "sph",
}


def _element_class(keyword):
    if keyword == '/PROP/TRUS':
        return 'truss'
    if keyword == '/PROP/STITCH':
        return 'spring'
    match = re.fullmatch(r'/PROP/TYPE(\d+)', keyword)
    return _PROPERTY_CLASSES.get(int(match.group(1))) if match else None


def _material_rules(keyword):
    match = re.fullmatch(r'/MAT/LAW(\d+)', keyword)
    if not match:
        return {}
    law = int(match.group(1))
    if law not in {0, 1, 2, 4, 6, 27, 36, 38, 42, 43, 44, 66, 70}:
        return {}
    suffix = '02_jc.F90' if law == 2 else f'{law:02d}.F'
    public = _PUBLIC + f'materials/mat/mat{law:03d}/hm_read_mat{suffix}'
    rules = {}
    def add(fields, key, label, zero='literal zero'):
        for name in fields.split():
            rules[name] = _Quantity('material.' + key, label, zero, public)
    add('rho_i', 'initial_density', 'Initial mass density')
    if law in {1, 2, 4, 6, 27, 36, 38, 42, 44, 66, 70}:
        add('rho_0' if law == 6 else 'Refer_Rho', 'reference_density',
            'Reference mass density', 'use initial density')
    if law in {0, 1, 2, 4, 27, 36, 38, 43, 44, 66, 70}:
        add({38:'E_0',70:'E0'}.get(law,'E'), 'young_modulus', 'Young modulus')
    if law in {0, 1, 2, 4, 27, 36, 42, 43, 44, 66, 70}:
        add('v' if law==70 else 'nu', 'poisson_ratio', 'Poisson ratio',
            'use 0.495' if law == 42 else 'literal zero')
    # Hydro LAW6's nu is a kinematic viscosity. It is deliberately absent
    # from the Poisson-ratio rule, despite the identical card spelling.
    if law in {2, 4, 6}:
        add('P_min' if law==6 else 'Pmin', 'pressure_cutoff',
            'Tensile pressure cutoff', 'use negative 1e20 pressure')
    if law in {2, 4, 27}:
        add('a sigma_y' if law==2 else 'a', 'jc_yield',
            'Johnson Cook initial yield stress', 'disable yielding' if law == 27 else 'literal zero')
        add('b', 'jc_hardening', 'Johnson Cook hardening coefficient')
        add('n', 'jc_exponent', 'Johnson Cook hardening exponent',
            'use 1.0001' if law == 4 else 'use 1')
        add('sigma_max0', 'stress_limit', 'Maximum equivalent stress', 'use 1e20 stress')
        add('c', 'jc_rate_coefficient', 'Johnson Cook strain rate coefficient')
        add('eps_dot_0' if law==27 else 'e_dot_0', 'reference_strain_rate',
            'Reference strain rate', 'set to 1 when the rate coefficient is zero')
        if law != 4:
            add('ICC', 'rate_limit_flag', 'Strain rate effect on stress limit', 'use 1')
    if law in {2,4}:
        for name, key, label, zero in [
            ('ep_max','failure_strain','Failure plastic strain','use 1e20 strain'),
            ('m','thermal_softening_exponent','Johnson Cook thermal-softening exponent','use 1'),
            ('Tmelt','melting_temperature','Melting temperature','use 1e20 temperature'),
            ('Tr','initial_temperature','Initial temperature','use 300 for nonpositive input'),
            ('T_max','maximum_temperature','Maximum temperature','use 1e20 temperature'),
        ]:
            add(name,key,label,zero)
        add('rho_Cp','volumetric_heat_capacity','Volumetric heat capacity',
            'disable heating' if law==2 else 'depends on the melting-temperature input')
    if law in {2,27,36,43,44,66,70}:
        zero = {36:'default filter for multiple curves',43:'default filter when smoothing is active',
                44:'default filter when smoothing or viscoplasticity is active'}.get(law,'no filter')
        add('Fcut' if law in {2,36,70} else 'F_cut', 'filter_frequency', 'Strain rate filter frequency', zero)
    if law in {27,43,44,66,70}:
        zero = {27:'enable when filter frequency is nonzero',43:'enable when filter frequency is nonzero',
                44:'enable for nonzero filter or viscoplasticity',66:'literal zero',70:'enable for positive filter frequency'}[law]
        add('Fsmooth' if law==70 else 'F_smooth','filter_enabled','Strain rate filtering flag',zero)
    return rules


def _property_rules(keyword, *, as_target=False):
    if keyword in {'/PROP/TYPE2','/PROP/TRUS'}:
        # Both spellings dispatch to HM_READ_PROP02, including defaults.
        public=_PUBLIC+'properties/hm_read_properties.F'
        return {
            'AREA':_Quantity('truss.area','Truss initial cross-sectional area',source=public),
            'GAP':_Quantity('truss.gap','Truss initial gap',source=public),
        }
    match = re.fullmatch(r'/PROP/TYPE(\d+)', keyword)
    if not match:
        return {}
    kind = int(match.group(1))
    folder = {0:'void',1:'shell',9:'shell',11:'shell',14:'solid',20:'thickshell',3:'beam',18:'beam'}.get(kind)
    if folder is None:
        return {}
    public = _PUBLIC + f'properties/{folder}/hm_read_prop{kind if kind==0 else str(kind).zfill(2)}.F'
    rules = {}
    def add(name,key,label,zero='literal zero'):
        rules[name] = _Quantity(f'{_element_class(keyword)}.{key}',label,zero,public)
    if kind in {0,1,9,11}:
        add('Thick','thickness','Shell thickness')
    if kind in {1,9,11}:
        names = [
            ('Ishell','I_shell','formulation','Shell formulation','use DEF_SHELL'),
            ('Ismstr','I_smstr','small_strain','Shell small-strain option','use DEF_SHELL, then 2'),
            ('Ish3n','I_sh3n','triangle_formulation','Triangle shell formulation','use shell default'),
            ('Idril','I_drill','drilling','Shell drilling option','use shell default'),
            ('P_thickfail','P_thick_fail','failed_thickness','Shell failed-thickness ratio','use 1 minus 1e-6'),
            ('hm','h_m','membrane_hourglass','Shell membrane hourglass coefficient','formulation-dependent default'),
            ('hf','h_f','bending_hourglass','Shell bending hourglass coefficient','formulation-dependent default'),
            ('hr','h_r','rotation_hourglass','Shell rotational hourglass coefficient','use 0.01'),
            ('dm','d_m','membrane_damping','Shell membrane damping','literal zero'),
            ('dn','d_n','numerical_damping','Shell numerical damping','formulation-dependent default'),
            ('Ashear','A_shear','shear_correction','Shell transverse shear correction','use 5/6'),
            ('Ithick','I_thick','thickness_update','Shell thickness-update flag','use shell default'),
            ('Iplas','I_plas','plastic_integration','Shell plastic-integration flag','use shell default'),
        ]
        for a,b,key,label,zero in names:
            add(b if kind==11 else a,key,label,zero)
        # TYPE11's layer count is intentionally not filled from another
        # property's quadrature count. Its layer rows need independent input.
        if kind in {1,9} or (kind==11 and not as_target):
            add('N','thickness_points','Through-thickness integration count',
                'literal zero' if kind==1 else 'use 1')
        if kind in {9,11}:
            for axis in 'XYZ':
                add('V_'+axis if kind==11 else 'V'+axis,'orientation_'+axis,
                    'Shell orientation vector '+axis,'default direction if all components are zero' if axis=='X' else 'literal zero')
    if kind in {14,20}:
        for a,b,key,label,zero in [
            ('Ismstr','I_smstr','small_strain','Solid small-strain option',
             'default except formulation 18' if kind==14 else 'default with negative-input normalization'),
            ('dn','d_n','numerical_damping','Solid assumed-strain damping','use 0.1 when applicable'),
            ('qa','q_a','linear_viscosity','Solid linear bulk viscosity','use 1.1'),
            ('qb','q_b','quadratic_viscosity','Solid quadratic bulk viscosity','use 0.05'),
            ('dtmin','dt_min','minimum_step','Solid minimum time step','literal zero'),
            ('Icontrol','Icontrol','stability_control','Solid stability control','use solid default'),
        ]:
            add(a if kind==14 else b,key,label,zero)
    if kind in {3,18}:
        for a,b,key,label,zero in [
            ('Ismstr','I_smstr','small_strain','Beam small-strain option','literal zero'),
            ('dm','d_m','axial_damping','Beam axial damping','literal zero'),
            ('df','d_f','bending_damping','Beam bending damping','use 0.01'),
            ('omega_DOF','omega_DOF','rotation_release','Beam rotational release code','literal zero'),
        ]:
            add(a if kind==3 else b,key,label,zero)
    return rules


def _rules(keyword, *, as_target=False):
    return _material_rules(keyword) if card_family(keyword)=='MAT' else _property_rules(keyword,as_target=as_target)


def _effective(card, names):
    return next((v.effective_value for v in card.fields if v.spec.name in names), None)


def _zero_meaning(card, rule):
    # LAW2's plastic-rate branch supplies a filter even for a zero Fcut.
    # The corresponding selector is not a shared quantity in other laws.
    if card.schema.keyword=='/MAT/LAW2' and rule.key=='material.filter_frequency':
        if _effective(card, {'flagVP'})==1:
            return 'plastic-rate branch uses a 10000-per-second filter'
    if rule.key in {'shell.membrane_hourglass','shell.bending_hourglass',
                    'shell.numerical_damping'}:
        return (rule.zero,_effective(card,{'Ishell','I_shell'}) or 0)
    return rule.zero


def _fixed_paths(schema):
    return {f'{row.key}[0].{spec.name}' for row in schema.rows
            if row.repeats == 1 and not row.rows
            for spec in row.fields if spec.kind!='blank'}


def _title(card):
    return next((value for value in card.fields if value.spec.kind=='text'
                 and 'title' in value.spec.name.casefold()),None)


def _nonempty(value):
    return value is not None and (not isinstance(value,str) or bool(value.strip()))


def prepare_type_change(source: CardDocument, target_keyword: str, *, registry=None,
                        target_values: Mapping[str,Any] | None=None) -> TypeChangeDraft:
    """Prepare a reviewable replacement, without changing a session or resource.

    Explicit zero is a value. It transfers only when both public readers give
    zero the same meaning. Repeated/nested data and unproved quantities are
    reported as dropped; the new card's missing inputs stay explicitly blank.
    """
    if source.errors:
        raise CardError('Repair invalid source values before changing its type.')
    registry=registry or CardRegistry.builtin()
    schema=registry.get(target_keyword,source.version)
    family=card_family(source.schema.keyword)
    if card_family(schema.keyword)!=family:
        raise CardError('A type change must stay within the material or property family.')
    source_class=_element_class(source.schema.keyword);target_class=_element_class(schema.keyword)
    if schema.keyword==source.schema.keyword:
        if target_values:
            raise CardError('Edit the existing card to change values without changing its type.')
        retained=tuple(FieldDecision(v.path,v.path,v.value,None,'Unchanged type retains its source value.')
                       for v in source.fields if _nonempty(v.value))
        return TypeChangeDraft(source,source.keyword,source.keyword,retained,(),(),(),source_class,target_class,'unchanged')
    newline=next((line[len(line.rstrip('\r\n')):] for line in source.lines if line.endswith(('\r','\n'))),'\n')
    values={v.path:v.value for v in source.fields if v.path.startswith('header.') and v.spec.name in schema.header_fields}
    identity=next((v for v in source.fields if v.path.startswith('header.') and v.spec.role=='identity'),None)
    if identity is None or not isinstance(identity.value,int) or isinstance(identity.value,bool) or identity.value<=0:
        raise CardError('The source card needs a positive native identity to preserve.')
    spelling=schema.keyword
    if target_keyword.strip().upper() in schema.aliases:
        spelling=target_keyword.strip().upper()
    elif not re.fullmatch(r'/(?:MAT/LAW|PROP/TYPE)\d+',source.keyword) and schema.aliases:
        spelling=schema.aliases[0]
    base=create_card(schema,values,version=source.version,newline=newline,keyword=spelling,use_defaults=False)
    old_title=_title(source);new_title=_title(base)
    if old_title is not None and new_title is not None:
        values[new_title.path]=old_title.value
    protected=set(values)|{'header.'+name for name in source.schema.header_fields if name in schema.header_fields}
    overrides=dict(target_values or {})
    if any(path in protected and value!=values.get(path) for path,value in overrides.items()):
        raise CardError('A type change preserves the native ID, unit reference and title.')
    values.update(overrides)
    candidate=create_card(schema,values,version=source.version,newline=newline,keyword=spelling,use_defaults=False)
    source_rules=_rules(source.schema.keyword);target_rules=_rules(schema.keyword,as_target=True)
    source_fixed=_fixed_paths(source.schema);target_fixed=_fixed_paths(schema)
    pending=[v for v in source.fields if not v.path.startswith('header.') and v is not old_title and _nonempty(v.value)]
    carried=[];dropped=[];warnings=[]
    for bound in source.fields:
        if bound.path.startswith('header.') and bound.spec.name not in schema.header_fields and _nonempty(bound.value):
            dropped.append(FieldDecision(bound.path,None,bound.value,None,
                'The target keyword has no corresponding header field.'))
            warnings.append(f'The target cannot preserve {bound.spec.name}={bound.value}; review target working units.')
    if old_title is not None and new_title is None and _nonempty(old_title.value):
        dropped.append(FieldDecision(old_title.path,None,old_title.value,None,'The target format has no title field.'))
    while pending:
        progressed=False;remaining=[]
        for bound in pending:
            rule=source_rules.get(bound.spec.name) if bound.path in source_fixed else None
            options=[v for v in candidate.fields if v.path in target_fixed and v.path not in values
                     and target_rules.get(v.spec.name) is not None and rule is not None
                     and target_rules[v.spec.name].key==rule.key]
            if len(options)!=1:
                remaining.append(bound);continue
            target=options[0];other=target_rules[target.spec.name]
            old_zero=_zero_meaning(source,rule);new_zero=_zero_meaning(candidate,other)
            if bound.value==0 and old_zero!=new_zero:
                dropped.append(FieldDecision(bound.path,target.path,bound.value,rule.label,
                    f'Zero has different input semantics: source {old_zero}; target {new_zero}.',
                    tuple(dict.fromkeys((rule.source,other.source)))))
                progressed=True;continue
            try:
                trial=dict(values);trial[target.path]=bound.value
                updated=create_card(schema,trial,version=source.version,newline=newline,keyword=spelling,use_defaults=False)
            except CardError as exc:
                dropped.append(FieldDecision(bound.path,target.path,bound.value,rule.label,
                    'The target format cannot retain this value: '+str(exc),(rule.source,other.source)))
                progressed=True;continue
            values=trial;candidate=updated
            carried.append(FieldDecision(bound.path,target.path,bound.value,rule.label,
                'Both public readers consume this physical quantity with compatible input semantics.',
                tuple(dict.fromkeys((rule.source,other.source)))))
            progressed=True
        pending=remaining
        if not progressed:
            break
    for bound in pending:
        rule=source_rules.get(bound.spec.name)
        reason=('Repeated or nested records require new target-specific input.' if bound.path not in source_fixed else
                'No unambiguous active target quantity is independently established; matching names are insufficient.')
        if source_class is not None and target_class is not None and source_class!=target_class:
            reason='The target uses a different element class; no cross-class quantity transfer is established.'
        dropped.append(FieldDecision(bound.path,None,bound.value,rule.label if rule else None,reason,
                                     (rule.source,) if rule else ()))
    for line in source.unmodeled_lines:
        if source.lines[line].strip():
            dropped.append(FieldDecision(f'unmodeled.line[{line}]',None,source.lines[line].rstrip('\r\n'),None,
                                         'Unmodeled source data is not assigned to a target field.'))
    if source_class!=target_class and (source_class or target_class):
        warnings.append(f'Element class changes from {source_class or "unknown"} to {target_class or "unknown"}; review every referencing PART and element.')
    if not source_rules or not target_rules:
        warnings.append('No cross-type quantity rule is established for this pair. Review every dropped and new field.')
    warnings.append('A shared input quantity does not preserve the constitutive law, coupled defaults, or numerical normalization.')
    warnings.append('This preview does not establish material/property/element compatibility or solver acceptance.')
    new_fields=tuple(FieldDecision(None,v.path,v.value,target_rules[v.spec.name].label if v.spec.name in target_rules else None,
        'Explicit target input.' if v.path in overrides else 'New target input remains blank; solver defaults may apply.',
        (target_rules[v.spec.name].source,) if v.spec.name in target_rules else ())
        for v in candidate.fields if not v.path.startswith('header.') and (new_title is None or v.path!=new_title.path)
        and not any(item.target_path==v.path for item in carried))
    comments=[line if line.endswith(('\r','\n')) else line+newline
              for line in source.lines[1:] if line.lstrip().startswith(('#','$'))]
    header_tail=re.match(r'^\s*\S+([ \t]+[#$].*)$',source.lines[0].rstrip('\r\n'))
    if header_tail:
        candidate=CardDocument(candidate.lines[0].rstrip('\r\n')+header_tail.group(1)+newline+
                               ''.join(candidate.lines[1:]),schema,source.version,preserve_blank_rows=True)
    if comments:
        candidate=CardDocument(candidate.lines[0]+''.join(comments)+''.join(candidate.lines[1:]),schema,source.version,preserve_blank_rows=True)
    if source.lines and not source.lines[-1].endswith(('\r','\n')):
        candidate=CardDocument(candidate.text.rstrip('\r\n'),schema,source.version,preserve_blank_rows=True)
    return TypeChangeDraft(candidate,source.keyword,spelling,tuple(carried),tuple(dropped),new_fields,
                           tuple(warnings),source_class,target_class,'public_quantity_rules' if source_rules and target_rules else 'explicit_unmapped')
