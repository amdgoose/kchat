"""Replay generic UI events through the actual generated Rust model and drawing code."""
import json,subprocess,os,hashlib
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont

def run(project,job,review):
    root=Path('/workspace/.build/smoke')/job;root.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'CARGO_TARGET_DIR':'/workspace/.build/cargo','CARGO_HOME':'/workspace/.cargo','TMPDIR':'/workspace/.tmp'}
    result=subprocess.run(['cargo','build','--release','--locked','--color','never'],cwd=project,env=env,capture_output=True,text=True,timeout=180)
    if result.returncode:raise ValueError((result.stdout+result.stderr)[-8000:])
    metadata=json.loads(subprocess.check_output(['cargo','metadata','--no-deps','--format-version','1'],cwd=project,env=env,text=True))
    package=next(p for p in metadata['packages'] if Path(p['manifest_path']).parent==Path(project))
    binary=Path(metadata['target_directory'])/'release'/next(t['name'] for t in package['targets'] if 'bin' in t['kind'])
    scenarios=review.get('scenarios',[])
    if not 1<=len(scenarios)<=5:raise ValueError('Functional reviewer must supply 1-5 interaction scenarios')
    checks=[]
    for index,scenario in enumerate(scenarios):
        events=scenario['events']
        if not isinstance(events,str) or len(events)>4000:raise ValueError('Invalid event script')
        script=root/(str(index)+'.events');output=root/(str(index)+'.json')
        script.write_text('T 3\nS\n'+events+'\nT 3\nS\n')
        p=subprocess.run([str(binary),'--kchat-smoke',str(script),str(output)],cwd=project,env=env,capture_output=True,text=True,timeout=20)
        if p.returncode or not output.exists():raise ValueError('The actual app could not replay its UI: '+(p.stdout+p.stderr)[-2000:])
        if output.stat().st_size>50*1024*1024:raise ValueError('UI trace too large')
        frames=json.loads(output.read_text());images=[];texts=[];draw_notes=[]
        for frame in (frames[0],frames[-1]):
            image=Image.new('RGB',(624,601),(18,22,34));draw=ImageDraw.Draw(image);text=[];blits=[];notes=[]
            for command in frame['commands']:
                kind,*args=command
                if kind=='rect':
                    x,y,w,h,r,g,b=args
                    if w>0 and h>0:
                        draw.rectangle((x,y,x+w-1,y+h-1),fill=(r,g,b))
                        for bx,by,bw,bh in blits:
                            if x<=bx and y<=by and x+w>=bx+bw and y+h>=by+bh:notes.append('A FILLED rect drawn AFTER a bitmap covers it completely; rect is not a border. Use frame() or draw the filled background BEFORE blit().')
                elif kind=='text':
                    x,y,value,r,g,b=args;draw.text((x,y),value,fill=(r,g,b));text.append(value)
                elif kind=='blit':
                    x,y,w,h,data=args
                    if len(data)!=w*h*6:raise ValueError('Pixel trace dimensions mismatch')
                    bitmap=Image.frombytes('RGB',(w,h),bytes.fromhex(data));image.paste(bitmap,(x,y));blits.append((x,y,w,h))
                    notes.append('Bitmap source at '+str((x,y,w,h))+' has '+str(len(bitmap.getcolors(maxcolors=w*h) or []))+' colors before later drawing commands.')
                else:raise ValueError('Unknown drawing command')
            images.append(image);texts.append('\n'.join(text));draw_notes.append('; '.join(notes) or 'No bitmap draw was recorded. Check actual calls, cache initialization, and matching blit dimensions.')
        region=scenario['region']
        if len(region)!=4 or any(not isinstance(v,int) for v in region):raise ValueError('Invalid verification region')
        x,y,w,h=region
        if w<1 or h<1:raise ValueError('Invalid verification region size')
        # Native painters clip to the client surface. A reviewer may specify
        # the outer window or a partially visible rectangle: compare its
        # visible intersection, without inventing a defect in the app itself.
        right=min(624,x+w);bottom=min(601,y+h);x=max(0,x);y=max(0,y)
        if right<=x or bottom<=y:raise ValueError('Functional review selected a wholly offscreen region; review the scenario rather than rewriting the app')
        w=right-x;h=bottom-y;region=[x,y,w,h]
        crops=[im.crop((x,y,x+w,y+h)) for im in images]
        colors=len(crops[0].getcolors(maxcolors=624*601) or [])
        changed=crops[0].tobytes()!=crops[1].tobytes()
        for number,image in enumerate(images):image.save(root/(str(index)+'-'+str(number)+'.png'))
        if colors<scenario['min_initial_colors']:raise ValueError('UI smoke '+scenario['name']+': initial content is blank/incomplete in the required area '+str(region)+' ('+str(colors)+' colors). Drawing evidence: '+draw_notes[0])
        if scenario['must_change'] and not changed:raise ValueError('UI smoke '+scenario['name']+': actual input events did not change the required content area')
        expected=scenario['expected_text']
        if expected and expected not in texts[-1]:raise ValueError('UI smoke '+scenario['name']+': expected visible text '+repr(expected)+' not found; actual text: '+texts[-1][:1000])
        for number,image in enumerate(images):image.save(root/(str(index)+'-'+str(number)+'.png'))
        checks.append({'name':scenario['name'],'passed':True,'changed':changed,'initial_colors':colors})
    return {'passed':True,'checks':checks,'scope':'Portable replay of real generated model, input callbacks and draw commands; not native Windows visual execution'}
