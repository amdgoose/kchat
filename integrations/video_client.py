import contextlib
import json
import shutil
import sys
import uuid
from pathlib import Path

def main():
    from gradio_client import Client, handle_file
    args=json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        client=Client('http://127.0.0.1:7862',verbose=False)
        image=handle_file(args['image']) if args.get('image') else None
        result=client.predict(args['prompt'],image,'HD · 1280 × 768',161,24,-1,0.8,api_name='/generate')
    video=result[0]
    if isinstance(video,dict): video=video.get('video') or video.get('path')
    if isinstance(video,dict): video=video.get('path')
    if not video or not Path(video).is_file(): raise RuntimeError(str(result[1])[-1600:])
    output=Path('/home/arnaud/HERMES/.hermes-web/generated-videos'); output.mkdir(exist_ok=True)
    target=output/('ltx-'+uuid.uuid4().hex+'.mp4'); shutil.copy2(video,target)
    print(json.dumps({'success':True,'file_path':str(target),'media_tag':'MEDIA:'+str(target),'width':1280,'height':768,'frames':161,'fps':24,'instruction':'Deliver MEDIA tag on its own line. Do not expose server filenames.'}))
if __name__=='__main__': main()
