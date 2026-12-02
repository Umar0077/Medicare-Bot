import unittest
from dataclasses import replace
from uuid import uuid4
from telephony.config import SimulationConfig
from telephony.models import CallIdentity
from telephony.capacity import Capacity,CapacityExceeded
from telephony.registry import CallRegistry,CorrelationError


class RegistryTests(unittest.TestCase):
    def test_provider_and_global_queue_budgets(self):
        cfg=SimulationConfig(provider_budget=1,global_queue_frames=1,max_pending=1)
        capacity=Capacity(cfg);registry=CallRegistry(capacity)
        a=CallIdentity();ta=registry.expect(a)
        with self.assertRaises(CapacityExceeded):registry.expect(CallIdentity())
        registry.connect(a.media_id,ta)
        b=CallIdentity();tb=registry.expect(b)
        with self.assertRaises(CapacityExceeded):registry.connect(b.media_id,tb)
        self.assertNotIn(b.internal_id,registry.entries)
        capacity.acquire_frame()
        with self.assertRaises(CapacityExceeded):capacity.acquire_frame()
        capacity.release_frame();registry.release(a.internal_id,ta)
        self.assertEqual(capacity.snapshot(),dict(active=0,pending=0,providers=0,queued=0))
    def setUp(self):
        self.now=0; self.capacity=Capacity(SimulationConfig(max_sessions=1)); self.registry=CallRegistry(self.capacity,lambda:self.now)
    def test_exclusive_owner_and_duplicate_media(self):
        i=CallIdentity(); token=self.registry.expect(i)
        with self.assertRaises(CorrelationError): self.registry.connect(i.media_id,uuid4())
        self.assertEqual(self.registry.connect(i.media_id,token),i)
        with self.assertRaises(CorrelationError): self.registry.connect(i.media_id,token)
        with self.assertRaises(CorrelationError): self.registry.release(i.internal_id,uuid4())
        self.registry.release(i.internal_id,token); self.registry.release(i.internal_id,token)
        self.assertEqual(self.capacity.snapshot()['active'],0)
    def test_capacity_rejection_releases_reservation(self):
        a,b=CallIdentity(),CallIdentity(); ta=self.registry.expect(a); tb=self.registry.expect(b)
        self.registry.connect(a.media_id,ta)
        with self.assertRaises(CapacityExceeded): self.registry.connect(b.media_id,tb)
        self.assertNotIn(b.internal_id,self.registry.entries)
        self.assertEqual(self.capacity.snapshot()['pending'],0)
    def test_ambiguous_linked_id_and_channel_alias(self):
        a=CallIdentity(); b=replace(CallIdentity(),linked=a.linked)
        ta=self.registry.expect(a); self.registry.expect(b)
        with self.assertRaises(CorrelationError): self.registry.correlate(a.pbx,linked=a.linked)
        self.registry.add_channel(a.internal_id,ta,'SIM_RENAMED')
        self.assertEqual(self.registry.correlate(a.pbx,channel='SIM_RENAMED'),a)
        with self.assertRaises(CorrelationError): self.registry.correlate(a.pbx)
    def test_expiration(self):
        a=CallIdentity(); self.registry.expect(a); self.now=6
        self.assertEqual(self.registry.expire(),[a.internal_id]); self.assertFalse(self.registry.entries)
    def test_disabled_defaults_and_real_identifiers_rejected(self):
        self.assertFalse(SimulationConfig.from_env({}).external_enabled)
        for env in ({'TELEPHONY_ENABLED':'true'},{'AMI_ENABLED':'true'},{'TELEPHONY_MODE':'production'},{'VICIDIAL_ENABLED':'true'}):
            with self.assertRaises(ValueError): SimulationConfig.from_env(env)
        with self.assertRaises(ValueError): CallIdentity(agent='real-agent')
