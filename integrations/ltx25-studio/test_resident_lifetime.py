import os,sys,time,json,subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from resident_runtime import PipelineBank,Cancellation,JobCancelled
from persistent_engine import PersistentEngine

def test_pipeline_switches_keep_both_instances_and_share_weight_registry():
    bank=PipelineBank();profile=('same-checkpoints','same-quantization');registry=bank.registry(profile,object)
    first,reused=bank.pipeline('generate',profile,object);assert not reused
    second,reused=bank.pipeline('retake',profile,object);assert not reused and first is not second
    assert bank.registry(profile,lambda:pytest.fail('Weights re-created')) is registry
    for mode,expected in [('generate',first),('retake',second)]*3:
        value,reused=bank.pipeline(mode,profile,lambda:pytest.fail('Pipeline re-created'));assert reused and value is expected
    assert bank.stats()=={'pipelines':2,'weight_profiles':1}

def test_new_profile_preserves_prior_weights_and_does_not_evict():
    bank=PipelineBank();old=bank.registry('old',object);new=bank.registry('new',object)
    assert new is not old and bank.registry('old',object) is old

def test_pinned_sources_are_reused_and_count_real_bytes(tmp_path):
    import torch
    from resident_weights import ResidentWeights
    from ltx_core.block_streaming.builder import StreamingModelBuilder
    path=tmp_path/'checkpoint';path.write_bytes(b'old weights')
    class Source:
        def __init__(self):self.tensor=torch.ones(4,dtype=torch.bfloat16)
        def __len__(self):return 1
        def get(self,i):return self.tensor
        def cleanup(self):pytest.fail('Live resident weights released')
    builder=SimpleNamespace(model_path=str(path),blocks_prefix='transformer_blocks',model_sd_ops=None,module_ops=(),fuse_rule=None,loras=())
    with patch.object(StreamingModelBuilder,'_build_pinned_source',lambda *args:(Source(),[])),patch.object(StreamingModelBuilder,'build'):
        owner=ResidentWeights();owner.install();build=StreamingModelBuilder._build_pinned_source
        first,_=build(builder,None,torch.bfloat16,None,None,[]);first.cleanup()
        second,_=build(builder,None,torch.bfloat16,None,None,[])
        assert first.owner is second.owner and owner.stats()['pinned_bytes']==8
        path.write_bytes(b'new different weights')
        third,_=build(builder,None,torch.bfloat16,None,None,[]);assert third.owner is not first.owner
        assert owner.stats()['sources']==2 and first.get(0).tolist()==[1,1,1,1]
        with pytest.raises(RuntimeError):owner.clear()

def test_cpu_weight_cache_refuses_accidental_eviction():
    from resident_weights import CPUWeightRegistry
    with pytest.raises(RuntimeError):CPUWeightRegistry().clear()

def test_cancel_is_checked_at_safe_forward_boundary(tmp_path):
    flag=tmp_path/'cancel';cancellation=Cancellation(flag);cancellation.check();flag.touch()
    with pytest.raises(JobCancelled):cancellation.check()

def test_cooperative_cancel_keeps_worker_for_next_job(tmp_path):
    (tmp_path/'persistent_worker.py').write_text('''import json,sys,time,os
from pathlib import Path
for line in sys.stdin:
 r=json.loads(line)
 if '--wait-cancel' in r['argv']:
  while not Path(r['cancel_path']).exists():time.sleep(.01)
  print(json.dumps({'id':r['id'],'code':130,'cancelled':True,'worker_reusable':True}),flush=True)
 else:print(json.dumps({'id':r['id'],'code':0,'worker_reusable':True}),flush=True)
''')
    engine=PersistentEngine(tmp_path)
    try:
        one=engine.start([sys.executable,'-u','runner','--wait-cancel'],tmp_path/'a.log',os.environ.copy());time.sleep(.05);one.cancel()
        assert one.wait(5)==130 and engine.worker.poll() is None
        two=engine.start([sys.executable,'-u','runner'],tmp_path/'b.log',os.environ.copy());assert two.wait(5)==0 and one.pid==two.pid
        assert not one.cancel_path.exists()
    finally:engine.close()

def test_idle_and_active_cancel_never_close_healthy_resident_worker():
    import app
    app.cancel_requested.clear()
    try:
        with patch.object(app,'process',None),patch.object(app.engine,'close') as close:
            assert 'mémoire' in app.cancel();close.assert_not_called()
        target=SimpleNamespace(poll=lambda:None,cancel=lambda:None)
        with patch.object(app,'process',target),patch.object(app.os,'killpg') as kill,patch.object(app.engine,'close') as close:
            app.cancel();kill.assert_not_called();close.assert_not_called()
    finally:app.cancel_requested.clear()
