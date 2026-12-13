'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const E=require('../static/simulator-engine-v6.js'),M=require('../qa/simulator-baselines/simulator-measurements-v7.js');
const cfg=extra=>E.normalize({...E.DEFAULTS,...E.MODELS.hf_qwen_qwen3_6_35b_a3b,...E.GPUS.mi210,...E.LINKS.xgmi_mi210,model:'hf_qwen_qwen3_6_35b_a3b',gpu:'mi210',gpus:2,link:'xgmi_mi210',topology:'direct',algorithm:'ring',...extra},true);
test('measurement scope matches only the measured model, GPU, precision, TP, batch and link',()=>{
  assert.ok(M.matching(cfg()));
  for(const extra of [{model:'hf_qwen_qwen3_5_35b_a3b'},{model:'hf_qwen_qwen3_6_27b'},{gpu:'mi325x'},{gpus:4},{batch:2},{bits:8},{kvBits:8},{link:'pcie4x16'},{topology:'host'},{algorithm:'tree'},{communicationBits:32}])assert.equal(M.matching(cfg(extra)),false,JSON.stringify(extra));
});
test('manually changed architecture or hardware does not acquire a measured badge',()=>{
  for(const extra of [{heads:32},{layers:48},{hidden:4096},{selected:16},{params:36},{shared:3},{state:0},{actualWeights:60},{weightOverhead:3},{bandwidth:3200},{compute:362}])assert.equal(M.matching(cfg(extra)),false,JSON.stringify(extra));
});
test('legacy Qwen preset can show the same server reference without changing its formula',()=>{
  assert.ok(M.matching(cfg({...E.MODELS.qwen35,model:'qwen35'})));
  const r=E.estimate(cfg());assert.ok(r.start.tps>200);assert.ok(r.runnable);
  assert.equal(E.estimate(cfg({memory:1})).runnable,false);
});
test('published decode and end-to-end references reproduce raw isolated engine measurements',()=>{
  const raw=require('../qa/simulator-baselines/simulator-kchat-reference-v7.json');
  for(const point of raw.enginePoints){
    const runs=raw.engineRuns.filter(r=>r.target_context===point.targetContext);
    assert.equal(runs.length,2);assert.equal(point.repeats,2);
    for(const run of runs){assert.equal(run.metrics_deltas.request_success_total,1);assert.equal(run.metrics_deltas.generation_tokens_total,run.output_tokens);const tps=(run.output_tokens-1)/run.metrics_deltas.request_decode_time_seconds_sum;assert.ok(Math.abs(run.client_decode_tps/tps-1)<.01);assert.ok(run.end_to_end_tps<run.client_decode_tps);}
    const median=(runs[0].client_decode_tps+runs[1].client_decode_tps)/2;assert.equal(point.decodeTps,median);
  }
  assert.ok(raw.enginePoints[1].decodeTps>85&&raw.enginePoints[1].decodeTps<95);
});
test('KChat reference uses the actual UI denominator, not decode time or streamed chunks',()=>{
  for(const p of M.data.kchatPoints){assert.equal(p.averageTps,p.outputTokens/p.seconds);assert.equal(p.files,0);assert.ok(p.averageTps>=60&&p.averageTps<70);assert.ok(p.inputTokens>24000);}
});
test('fixed reference values are not interpolated or applied as an efficiency factor',()=>{
  const before=JSON.stringify(M.data);for(const context of [0,4096,65536])M.matching(cfg({context}));assert.equal(JSON.stringify(M.data),before);assert.equal(M.data.enginePoints.length,3);
});
