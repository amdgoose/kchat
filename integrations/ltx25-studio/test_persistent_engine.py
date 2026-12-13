import os
from pathlib import Path
import signal
import sys
import time

import pytest
from persistent_engine import PersistentEngine


@pytest.fixture
def engine(tmp_path):
    (tmp_path/'persistent_worker.py').write_text('''import json,sys,time,os
for line in sys.stdin:
    request=json.loads(line)
    if '--crash' in request['argv']: sys.exit(7)
    if '--sleep' in request['argv']: time.sleep(60)
    code=int('--fail' in request['argv'])
    print(json.dumps({'id':request['id'],'code':code,'worker_pid':os.getpid()}),flush=True)
    if code: break
''')
    manager = PersistentEngine(tmp_path)
    yield manager
    manager.close()


def start(engine, *flags):
    return engine.start([sys.executable,'-u','engine_runner.py',*flags], engine.root/'job.log', os.environ.copy())


def test_reuses_one_worker_and_keeps_it_alive_after_success(engine):
    first=start(engine)
    assert first.wait(5)==0
    second=start(engine)
    assert second.wait(5)==0 and first.pid==second.pid
    assert engine.worker.poll() is None


@pytest.mark.parametrize('flag',['--crash','--fail'])
def test_worker_recovers_after_failed_job(engine,flag):
    first=start(engine,flag)
    assert first.wait(5)!=0
    second=start(engine)
    assert second.wait(5)==0 and first.pid!=second.pid


def test_cancel_kills_only_worker_and_next_job_restarts(engine):
    first=start(engine,'--sleep')
    with pytest.raises(RuntimeError,match='busy'):
        start(engine)
    os.killpg(first.pid,signal.SIGTERM)
    assert first.wait(5)!=0
    second=start(engine)
    assert second.wait(5)==0 and first.pid!=second.pid


def test_close_releases_idle_worker(engine):
    first=start(engine)
    assert first.wait(5)==0
    worker=engine.worker
    engine.close()
    assert worker.poll() is not None and engine.worker is None


def test_deadline_terminates_stuck_worker(engine):
    first=start(engine,'--sleep')
    first.started-=1801
    first.poll()
    assert first.wait(5)!=0


def test_borrowed_source_does_not_destroy_retained_weights():
    from resident_weights import BorrowedSource
    class Source:
        def __init__(self): self.values={0:b'weights'}
        def get(self,index): return self.values[index]
        def __len__(self): return len(self.values)
        def cleanup(self): self.values.clear()
    owner=Source()
    BorrowedSource(owner).cleanup()
    assert BorrowedSource(owner).get(0)==b'weights'
    owner.cleanup()
    assert len(owner)==0


def test_cpu_registry_is_immutable_and_does_not_cache_consumed_block_dicts():
    import torch
    from resident_weights import CPUWeightRegistry
    from ltx_core.loader.primitives import StateDict
    from ltx_core.loader.sd_ops import SDOps
    registry=CPUWeightRegistry()
    tensor=torch.tensor([1.,2.])
    state=StateDict({'weight':tensor},torch.device('cpu'),8,{torch.float32})
    registry.add(['model'],None,state)
    tensor.zero_()
    assert registry.get(['model'],None).sd['weight'].tolist()==[1.,2.]
    ops=SDOps('stream__blocks')
    registry.add(['model'],ops,state)
    assert registry.get(['model'],ops) is None
