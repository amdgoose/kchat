/* Fixed public QA measurements, not predicted or automatically recalibrated. */
(function(root){
  'use strict';
  const data={"measuredUTC":"2026-12-01T09:57:32Z","model":"Qwen3.6-35B-A3B","gpu":"AMD Instinct MI210","gpuCount":2,"profile":"vLLM 0.31.0+rocm723 / ROCm 7.2 / TRITON_ATTN / AITER disabled / custom all-reduce disabled","enginePoints":[{"targetContext":512,"minContext":564,"maxContext":565,"decodeTps":91.66056233347146,"endToEndTps":87.08852405296957,"ttftSeconds":0.15555039420723915,"outputTokens":256,"repeats":2},{"targetContext":4096,"minContext":4144,"maxContext":4149,"decodeTps":89.80865283976568,"endToEndTps":80.23255649808398,"ttftSeconds":0.3498380659148097,"outputTokens":256,"repeats":2},{"targetContext":16384,"minContext":16434,"maxContext":16436,"decodeTps":83.34044651249062,"endToEndTps":56.01596940380722,"ttftSeconds":1.5091348877176642,"outputTokens":256,"repeats":2}],"kchatPoints":[{"language":"fr","inputTokens":24969,"outputTokens":1162,"seconds":19.2,"averageTps":60.520833333333336,"firstVisibleSeconds":2.697241211310029,"files":0},{"language":"en","inputTokens":24962,"outputTokens":1136,"seconds":17.6,"averageTps":64.54545454545455,"firstVisibleSeconds":4.745596112683415,"files":0}]};
  function matching(c){
    if(!['qwen35','hf_qwen_qwen3_6_35b_a3b'].includes(c.model)||c.gpu!=='mi210'||c.gpus!==2||c.bits!==16||c.batch!==1||c.kvBits!==16)return false;
    if(c.link!=='xgmi_mi210'||c.topology!=='direct'||c.algorithm!=='ring'||c.communicationBits!==16)return false;
    const shape={layers:40,attentionLayers:10,localLayers:0,heads:16,kvHeads:2,headDim:256,hidden:2048,experts:256,selected:8,window:0,kvElements:0,kvReplicated:0};
    if(c.architecture!=='moe'||Object.entries(shape).some(([key,value])=>c[key]!==value))return false;
    // Both shipped presets describe this checkpoint. Manual architecture or GPU
    // changes must not acquire a misleading measured badge.
    const nominal=c.model==='qwen35'?35:35.951823;
    return Math.abs(c.params-nominal)<1e-6&&c.shared===2&&Math.abs(c.state-.0604248046875)<.001&&c.actualWeights===0&&c.weightOverhead===0&&c.bandwidth===1600&&c.compute===181;
  }
  const api={data,matching};
  if(typeof module==='object'&&module.exports)module.exports=api;else root.KChatSimMeasurements=api;
})(globalThis);
