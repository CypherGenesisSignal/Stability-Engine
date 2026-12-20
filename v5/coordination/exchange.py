"""B04. Structural projection at the existing gate. No external backend."""
from copy import deepcopy
import math
import re

from core.interposer import InvariantInterposer
from mocks.mock_geometry_coprocessor import MockGeometryCoprocessor

FIELDS = ('sequence_index','radial_drift','phase_noise','vector_magnitude','topology')
WIRE = set(FIELDS) | {'_interposer_cleared','interposer_trace_hash'}
RETURN = {'status','interposer_trace_hash','coherent','topology','curvature_metrics',
          'constraint_resolution','trace_hash','refusal_code'}
METRICS = {'golden_radius','ideal_angle','radial_deviation','phase_deviation',
           'curvature_index','vector_magnitude','within_corridor'}
PRIORITY = ('invariant_protection','continuity_preservation','capability_limitation','task_resolution')


def require(ok, label):
    if not ok:
        raise ValueError(label)


def number(x):
    return type(x) in (float,int) and 0 <= x <= 1e308 and math.isfinite(x)


def hex_id(x,n):
    return type(x) is str and re.fullmatch('[0-9a-f]{'+str(n)+'}', x) is not None


def project(clean):
    # Only the fixed R3 metric handoff is supported. Reject unmodeled extensions.
    required = set(FIELDS) | {'_interposer_cleared'}
    require(type(clean) is dict and all(type(k) is str for k in clean)
            and required <= clean.keys() <= required | {'entity_hash','coherence_score'},
            'unexpected structural schema')
    require(clean['_interposer_cleared'] is True and type(clean['topology']) is str
            and clean['topology']=='fibonacci_spiral', 'invalid handoff')
    require(type(clean['sequence_index']) is int and 0 <= clean['sequence_index'] <= 70,
            'outside mock index range')
    require(all(number(clean[k]) for k in FIELDS[1:4]) and clean['phase_noise'] <= math.pi,
            'invalid projection')
    return {k:clean[k] for k in FIELDS}


class FixtureGate(InvariantInterposer):
    """Inherit all phase checks, lifetime checks, binding, dispatch and echo verification."""
    def sanitize_for_geometry(self,request):
        sanitized = super().sanitize_for_geometry(request)
        sanitized['payload'] = project(sanitized.get('payload'))
        return sanitized


def check_return(reply,trace):
    require(type(reply) is dict and set(reply)==RETURN and all(type(k) is str for k in reply),
            'invalid result schema')
    require(all(type(reply[k]) is str for k in ('status','topology','constraint_resolution',
            'interposer_trace_hash','trace_hash')) and reply['interposer_trace_hash']==trace
            and hex_id(trace,24) and hex_id(reply['trace_hash'],16), 'invalid geometry receipt')
    require(reply['status']=='assessed' and reply['refusal_code'] is None and
            reply['topology']=='fibonacci_spiral' and type(reply['coherent']) is bool and
            reply['constraint_resolution'] in PRIORITY, 'invalid assessment')
    metrics=reply['curvature_metrics']
    require(type(metrics) is dict and set(metrics)==METRICS and all(type(k) is str for k in metrics)
            and metrics['within_corridor'] is reply['coherent']
            and all(number(metrics[k]) for k in METRICS-{'within_corridor'}),
            'invalid structural response')
    return deepcopy(reply)


class RecordedMock(MockGeometryCoprocessor):
    """Capture detached structural data only. Existing mock must echo the live receipt."""
    def __init__(self):
        super().__init__()
        self.calls=[]

    def evaluate_sanitized_payload(self,payload):
        require(type(payload) is dict and set(payload)==WIRE and
                all(type(k) is str for k in payload) and hex_id(payload['interposer_trace_hash'],24),
                'invalid geometry envelope')
        body=project({k:v for k,v in payload.items() if k!='interposer_trace_hash'})
        trace=payload['interposer_trace_hash']
        result=super().evaluate_sanitized_payload(dict(payload))
        if type(result) is dict and result.get('status')=='refused':
            # Preserve an explicit denial, never carry arbitrary diagnostic text out.
            from core.types import RefusalCode
            code=result.get('refusal_code')
            return dict(status='refused',reason='Geometry refused',
                        refusal_code=code if type(code) is RefusalCode else 'GEOMETRY_REFUSED')
        safe=check_return(result,trace)
        self.calls.append(dict(structure=body, reply=deepcopy(safe)))
        return safe
