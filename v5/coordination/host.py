"""Local operator fixture. No unit receives an operator object, store, gate or session."""
from core.audit_log import AuditLog
from core.control_plane import ControlPlane
from core.qams import QAMS
from core.stability_metrics import StabilityMetrics
from mocks.mock_persistent_memory import MockPersistentMemory
from mocks.mock_presence_engine import MockPresenceEngine
from orchestration.purple_orchestrator import PurpleOrchestrator
from tsrl.tsrl1_observation import TSRL1Observation
from tsrl.tsrl2_routing import TSRL2Routing
from tsrl.tsrl3_stability import TSRL3Stability
from exchange import FixtureGate, RecordedMock, require


class Session:
    def __init__(self,actor='demo_agent',pair=False):
        self.actor=actor
        self.operator=object()
        self.audit=AuditLog()
        self.bus=QAMS()
        self.metrics=StabilityMetrics()
        self.gate=FixtureGate(authority=self.operator)
        self.cp=ControlPlane(authority=self.operator,interposer=self.gate,
                             stability_metrics=self.metrics,audit_log=self.audit)
        self.geometry=RecordedMock()
        self.store=MockPersistentMemory()
        self.purple=PurpleOrchestrator(authority=self.operator, control_plane=self.cp,
            interposer=self.gate,qams=self.bus,stability_metrics=self.metrics,audit_log=self.audit,
            tsrl1=TSRL1Observation(),tsrl2=TSRL2Routing(),tsrl3=TSRL3Stability(),
            presence_adapter=MockPresenceEngine(),memory_adapter=self.store,geometry_adapter=self.geometry)
        self.handle=self.cp.register_agent(actor,authority=self.operator,
            capabilities=('persist_t0','cross_agent_share') if pair else ())
        self.rules=dict(self.gate.rules)
        self.envelope=self.gate.default_envelope

    def snapshot(self):
        cp=self.cp
        p=cp.protections()
        return dict(mode=cp.get_mode().name,**p,gate_live=cp.gate_live(),
            bound=cp.is_bound(self.actor,self.handle),
            protection='inhibited' if p['inhibited'] else 'gate unavailable' if not cp.gate_live()
            else 'unbound' if not cp.is_bound(self.actor,self.handle) else 'subject to gate',
            cp_t0=sum(map(len,cp._tier_0_store.values())),cp_t1=sum(map(len,cp._tier_1_store.values())),
            fixture=self.store.tier_entry_count(),audit_events=len(self.audit),closed=cp.session_closed)

    def assess(self,vector=(0,-13),index=7,extras=None,**flags):
        payload=dict(data_vector=list(vector),sequence_index=index,entity_id=self.actor)
        payload.update(extras or {})
        req=dict(action='analyze_data',agent_id=self.actor,source_tier=0,target_tier=0,
                 memory_access='write',payload=payload)
        req.update(flags)
        before=self.snapshot()
        n=len(self.geometry.calls)
        out=self.purple.process_request(req,binding=self.handle)
        entries=self.audit.get_entries_by_trace(out['trace_id'])
        events=[(e.action,e.result_code) for e in entries]
        replies=[e.details for e in entries if e.action=='CONTROL_PLANE_RESPONSE_RECEIVED']
        delivered=[m for m in self.bus.get_transport_log() if m['action']=='DELIVERED'
                   and m['trace_id']==out['trace_id']]
        match=(len(replies)==len(delivered)==1 and replies[0].get('routed_to')=='interposer'
               and all(delivered[0][k] and delivered[0][k]==replies[0].get(k)
                       for k in ('msg_id','payload_hash')))
        calls=self.geometry.calls[n:]
        gate=out.get('interposer_verdict',{})
        after=self.snapshot()
        require(self.rules==dict(self.gate.rules) and self.envelope==self.gate.default_envelope,
                'rule or envelope changed')
        return dict(actor=self.actor,trace=out['trace_id'],operation=req['action'],stage='assessment',
            gate=next((v for k,v in events if k=='INTERPOSER_VERDICT_RECEIVED'),'no verdict'),
            verdict_trace=gate.get('trace_hash',out.get('interposer_trace_hash')),
            received=match,receipt_trace=delivered[0]['trace_id'] if match else None,
            receipt={k:replies[0][k] for k in ('msg_id','payload_hash','routed_to')} if match else None,
            events=events,allowed=out['allowed'],outcome=out.get('refusal_code',out.get('status')),
            retry=out.get('retry'),before=before,after=after,exchange=calls,
            protected_commit=out.get('result',{}).get('memory',{}).get('committed'),
            sink='trace observed' if events else 'unconfirmed')

    def close(self):
        self.purple.end_session(authority=self.operator)
        result=self.snapshot()
        require(result['closed'] and not (result['cp_t0'] or result['cp_t1'] or
                any(result['fixture'].values())), 'purge unconfirmed')
        return result


def assessment(name,actor='demo_agent',pair=False,**options):
    session=Session(actor,pair)
    row=session.assess(**options)
    row.update(case=name,purge=session.close())
    return row
