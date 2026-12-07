"""Frozen two-request TTFT/quality tests; never connects to production."""
from pathlib import Path
import argparse,asyncio,hashlib,json,time,statistics
import httpx
from transformers import AutoTokenizer
from cases import CASES,messages,check,token_count
R=Path(__file__).parent;URL='http://127.0.0.1:8019'

def raw_tokens(tokenizer,length,index):
    tag=tokenizer.encode(hashlib.sha256(f'scheduler-frozen-{length}-{index}'.encode()).hexdigest()+'\n',add_special_tokens=False)
    phrase=tokenizer.encode('Les performances doivent être mesurées à contexte identique. Un agent consulte les documents, calcule et répond précisément en français.\n',add_special_tokens=False)
    return (tag+phrase*((length//len(phrase))+1))[:length]

class State:
    def __init__(self):
        self.headers=asyncio.Event();self.first_event=asyncio.Event();self.after16=asyncio.Event()
        self.started=None;self.first=None;self.ticks=[];self.usage={};self.total=None

async def raw(client,headers,tokens,count,state):
    body={'model':'qwen3.6-35b-a3b','prompt':tokens,'max_tokens':count,'ignore_eos':True,'temperature':0,'top_p':1,'seed':123,'stream':True,'stream_options':{'include_usage':True}}
    state.started=time.perf_counter()
    async with client.stream('POST',URL+'/v1/completions',headers=headers,json=body) as response:
        response.raise_for_status();state.headers.set()
        async for line in response.aiter_lines():
            if not line.startswith('data: ') or line[6:]=='[DONE]':continue
            item=json.loads(line[6:]);state.usage=item.get('usage') or state.usage
            if any(c.get('text') for c in item.get('choices',[])):
                now=time.perf_counter();state.ticks.append(now)
                if state.first is None:state.first=now;state.first_event.set()
                if len(state.ticks)>=16:state.after16.set()
    state.total=time.perf_counter()-state.started
    assert state.first is not None and state.usage['completion_tokens']==count

def raw_stats(state):
    cached=(state.usage.get('prompt_tokens_details') or {}).get('cached_tokens')
    gaps=[b-a for a,b in zip(state.ticks,state.ticks[1:])]
    return {'ttft_s':state.first-state.started,'total_s':state.total,'input_tokens':state.usage['prompt_tokens'],'cached_tokens':cached,'cold_verified':cached==0,'decode_tps':(state.usage['completion_tokens']-1)/(state.ticks[-1]-state.first),'gap_max_s':max(gaps),'gap_p95_s':sorted(gaps)[int(.95*(len(gaps)-1))]}

async def quality_reply(client,headers,tokenizer,fixed,seed):
    body={'model':'qwen3.6-35b-a3b','messages':fixed,'max_tokens':32768,'temperature':.6,'top_p':.95,'top_k':20,'min_p':0.,'presence_penalty':0.,'repetition_penalty':1.,'seed':seed,'thinking_token_budget':2048,'chat_template_kwargs':{'enable_thinking':True},'stream':True,'stream_options':{'include_usage':True}}
    start=time.perf_counter();first=visible=None;reason=[];answer=[];usage={};finish=None
    async def consume():
        nonlocal first,visible,usage,finish
        async with client.stream('POST',URL+'/v1/chat/completions',headers=headers,json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith('data: ') or line[6:]=='[DONE]':continue
                item=json.loads(line[6:]);usage=item.get('usage') or usage
                for choice in item.get('choices',[]):
                    delta=choice.get('delta') or {};hidden=delta.get('reasoning_content') or delta.get('reasoning') or '';text=delta.get('content') or '';now=time.perf_counter()
                    if (hidden or text) and first is None:first=now-start
                    if text.strip() and visible is None:visible=now-start
                    answer.append(text);reason.append(hidden);finish=choice.get('finish_reason') or finish
    error=None
    try:await asyncio.wait_for(consume(),150)
    except Exception as exc:error=type(exc).__name__+': '+str(exc)
    return {'first_engine_s':first,'first_visible_s':visible,'total_s':time.perf_counter()-start,'input_tokens':usage.get('prompt_tokens'),'expected_input_tokens':token_count(tokenizer,fixed),'cached_tokens':(usage.get('prompt_tokens_details') or {}).get('cached_tokens'),'output_tokens':usage.get('completion_tokens'),'reasoning_tokens_estimated':len(tokenizer.encode(''.join(reason),add_special_tokens=False)),'answer':''.join(answer),'finish_reason':finish,'error':error,'messages_sha256':hashlib.sha256(json.dumps(fixed,sort_keys=True,ensure_ascii=False).encode()).hexdigest()}

async def underload(client,headers,tokenizer,index,callback):
    background=State();task=asyncio.create_task(raw(client,headers,raw_tokens(tokenizer,98304,20000+index),128,background))
    try:
        await asyncio.wait_for(background.headers.wait(),10)
        await asyncio.sleep(.1)
        assert background.first is None,'Long prefill finished before probe; not a valid overlap'
        result=await callback()
        await task
        return result,raw_stats(background)
    finally:
        if not task.done():task.cancel()
        await asyncio.gather(task,return_exceptions=True)

async def run(args):
    key=dict(line.split('=',1) for line in (R/'lab.env').read_text().splitlines() if '=' in line)['VLLM_API_KEY'];headers={'Authorization':'Bearer '+key}
    tokenizer=AutoTokenizer.from_pretrained('/home/arnaud/HERMES/models/Qwen3.6-35B-A3B',local_files_only=True)
    output=R/(args.phase+'.jsonl');assert not output.exists()
    def record(row):
        row.update(phase=args.phase,threshold=args.threshold)
        with output.open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        print(json.dumps({k:v for k,v in row.items() if k not in ['answer','validation_error']},ensure_ascii=True),flush=True)
    async with httpx.AsyncClient(timeout=180,trust_env=False) as client:
        if args.mode=='perf':
            for length in [65536,98304]:
                for index in [99,0,1,2]:
                    state=State();await raw(client,headers,raw_tokens(tokenizer,length,index),128,state)
                    row=raw_stats(state);assert row['cold_verified']
                    record({'type':'warmup' if index==99 else 'single','context':length,'index':index,**row})
            for index in range(3):
                async def probe(index=index):
                    state=State();await raw(client,headers,raw_tokens(tokenizer,1024,10000+index),128,state);return raw_stats(state)
                result,background=await underload(client,headers,tokenizer,index,probe)
                assert result['cold_verified'] and background['cold_verified']
                record({'type':'queued_short','index':index,'probe':result,'background':background})
            for index in range(2):
                decode=State();task=asyncio.create_task(raw(client,headers,raw_tokens(tokenizer,4096,30000+index),512,decode))
                try:
                    await asyncio.wait_for(decode.after16.wait(),30)
                    long=State();await raw(client,headers,raw_tokens(tokenizer,98304,31000+index),128,long);await task
                    assert raw_stats(long)['cold_verified']
                    record({'type':'ongoing','index':index,'decode':raw_stats(decode),'background':raw_stats(long)})
                finally:
                    if not task.done():task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
        else:
            index=100
            for context in [16000,96000]:
                for name,prompt in CASES:
                    fixed=messages(tokenizer,context,name,prompt)
                    for seed in [123,321]:
                        async def probe(fixed=fixed,seed=seed):return await quality_reply(client,headers,tokenizer,fixed,seed)
                        result,background=await underload(client,headers,tokenizer,index,probe);index+=1
                        assert background['cold_verified']
                        valid,detail=await asyncio.to_thread(check,name,result['answer']) if not result['error'] else (False,result['error'])
                        record({'type':'quality','context':context,'case':name,'seed':seed,**result,'background':background,'pass':valid,'validation_error':detail})

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',required=True);p.add_argument('--threshold',type=int,required=True,choices=[0,2048,4096]);p.add_argument('--mode',choices=['perf','quality'],required=True)
    asyncio.run(run(p.parse_args()))
