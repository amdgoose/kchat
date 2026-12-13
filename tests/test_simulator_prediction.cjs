'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const E=require('../static/simulator-engine-v6.js');
const config={...E.DEFAULTS,...E.MODELS.hf_qwen_qwen3_6_35b_a3b,...E.GPUS.mi210,...E.LINKS.xgmi_mi210,model:'hf_qwen_qwen3_6_35b_a3b',gpu:'mi210',gpus:2,link:'xgmi_mi210',context:4096,output:256};
test('user measurements never calibrate the prediction, timings, physical budget or curve inputs',()=>{
  const baseline=E.estimate({...config,observed:0});
  for(const observed of [2,65,90,255,1000]){
    const r=E.estimate({...config,observed});for(const key of ['start','ideal','prompt','memory','ttft','e2e','averageTps','runnable'])assert.deepEqual(r[key],baseline[key],key);
    assert.equal(r.observed.predictionRatio,observed/baseline.start.tps*100);
  }
});
test('prediction follows editable assumptions without fitting user observations',()=>{
  const r=E.estimate({...config,observed:65}),slow=E.estimate({...config,bwEfficiency:35,observed:65});
  assert.ok(slow.start.tps<r.start.tps);assert.equal(slow.observed.latency,r.observed.latency);assert.equal(slow.ideal.tps,r.ideal.tps);
  assert.ok(r.start.tps>250&&r.start.tps<260);assert.ok(r.ideal.tps>500&&r.ideal.tps<510);
});
test('measurement does not make an invalid memory configuration executable',()=>{
  const r=E.estimate({...config,memory:1,observed:65});assert.equal(r.runnable,false);assert.equal(r.feasible,false);
});
