"""Warm generation AND audiovisual continuation before declaring LTX ready."""
import json,os,secrets,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def main():
    if os.environ.get('LTX_PERSISTENT_ENGINE')!='1' or os.environ.get('LTX_OFFLOAD_MODE')!='cpu':return
    from gradio_client import Client,handle_file
    from PIL import Image
    nonce=secrets.token_hex(16);run=ROOT/'benchmarks/startup'/(time.strftime('%Y%m%d-%H%M%S')+'-'+nonce[:8]);run.mkdir(parents=True)
    report={'status':'warming','started':time.time(),'profiles':[]};report_path=ROOT/'benchmarks/startup-latest.json'
    def save():report_path.write_text(json.dumps(report,indent=2));(run/'result.json').write_text(json.dumps(report,indent=2))
    save()
    try:
        url='http://127.0.0.1:'+os.environ.get('LTX_PORT','7862')
        for _ in range(90):
            try:
                if urllib.request.urlopen(url+'/config',timeout=2).status==200:break
            except Exception:pass
            time.sleep(1)
        else:raise RuntimeError('Private LTX API did not become ready')
        image=run/'reference.png';Image.linear_gradient('L').resize((1280,768)).convert('RGB').save(image)
        client=Client(url,verbose=False);seed=17011213
        from core import MODELS,FILES
        print('LTX startup: sequential checkpoint prefetch before building permanent RAM caches',flush=True)
        prefetch_started=time.monotonic();prefetch_bytes=0
        for name in FILES.values():
            with (MODELS/name).open('rb',buffering=0) as stream:
                os.posix_fadvise(stream.fileno(),0,0,os.POSIX_FADV_SEQUENTIAL)
                while block:=stream.read(16*1024**2):prefetch_bytes+=len(block)
        report['prefetch']={'bytes':prefetch_bytes,'seconds':round(time.monotonic()-prefetch_started,3)};save()
        first=ROOT/'outputs'/('kchat-sequence-'+nonce+'-0');second=ROOT/'outputs'/('kchat-sequence-'+nonce+'-1')
        prompt='A quiet landscape in soft natural light, gentle camera movement. Only quiet wind ambience, no voices or speech.'
        print('LTX startup: warming persistent HD generation weights',flush=True)
        client.submit(prompt,handle_file(str(image)),None,seed,nonce+'-0',api_name='/sequence_segment').result(timeout=1200)
        first_meta=json.loads((first/'parameters.json').read_text());assert first_meta['exit_code']==0
        report['profiles'].append({'mode':'generate','seconds':first_meta['seconds'],'engine':first_meta['engine']});save()
        print('LTX startup: warming persistent HD continuation weights',flush=True)
        client.submit(prompt,None,handle_file(str(first/'video.mp4')),seed+1,nonce+'-1',api_name='/sequence_segment_continuous').result(timeout=1200)
        second_meta=json.loads((second/'parameters.json').read_text());assert second_meta['exit_code']==0
        report['profiles'].append({'mode':'retake','seconds':second_meta['seconds'],'engine':second_meta['engine']})
        assert first_meta['engine']['worker_pid']==second_meta['engine']['worker_pid']
        assert second_meta['engine']['resident_bank']['pipelines']==2
        assert second_meta['engine']['cache']['all_sources_pinned']
        assert second_meta['engine']['registry_cache']['bytes']==second_meta['engine']['registry_cache']['pinned_bytes']
        for index,path in enumerate((first,second)):
            if path.parent.resolve()!=(ROOT/'outputs').resolve():raise RuntimeError('Unexpected warmup location')
            path.rename(run/('render-'+str(index)))
        report.update(status='ready',finished=time.time(),seconds=round(time.time()-report['started'],3),engine=second_meta['engine'])
        print('LTX startup: both profiles ready, pinned CPU weights retained, worker '+str(second_meta['engine']['worker_pid']),flush=True)
    except Exception as exc:
        report.update(status='failed',finished=time.time(),error=type(exc).__name__+': '+str(exc)[:300]);print('LTX startup warmup failed: '+report['error'],flush=True)
    finally:save()

if __name__=='__main__':main()
