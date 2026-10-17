"""Replay generic UI events through the actual generated Rust model and drawing code."""
import json,subprocess,os,hashlib,re
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont

def expand_events(events,commands):
    rectangles=[c[1:5] for c in commands if c[0]=='rect' and c[3]>=20 and c[4]>=15]
    expanded=[]
    for line in events.replace(';','\n').splitlines():
        line=line.strip()
        if not line:continue
        command,_,argument=line.partition(' ');argument=argument.strip()
        if argument.startswith('"') and argument.endswith('"'):
            argument=json.loads(argument)
        if command=='B':
            choices=[]
            for c in commands:
                if c[0]!='text' or c[3]!=argument:continue
                tx,ty=c[1:3]
                containing=[r for r in rectangles if r[0]<=tx<r[0]+r[2] and r[1]<=ty<r[1]+r[3]]
                if containing:
                    x,y,w,h=min(containing,key=lambda r:r[2]*r[3]);choices.append((w*h,x+w//2,y+h//2))
                else:choices.append((10**9,tx+max(1,len(argument)*3),ty+5))
            if not choices:raise ValueError('Review scenario names no actual visible control: '+argument)
            _,x,y=min(choices)
            if not (0<=x<624 and 0<=y<601):raise ValueError('Actual control is outside the visible client: '+argument)
            expanded.extend((f'D {x} {y} 1',f'U {x} {y} 1'))
        elif command=='TYPE':
            if len(argument)>100:raise ValueError('Typing scenario too long')
            for ch in argument:
                key={'+':107,'-':109,'*':106,'/':111,'.':110,'=':13}.get(ch,ord(ch.upper()) if ch.isascii() else 0)
                expanded.extend((f'K {key}',f'C {13 if ch=="=" else ord(ch)}'))
        elif command=='KEY':
            key={'ENTER':13,'BACKSPACE':8,'ESCAPE':27,'SPACE':32}.get(argument.upper())
            if key is None:raise ValueError('Unknown named key in review scenario')
            expanded.extend((f'K {key}',f'C {key}'))
        else:
            parts=line.split();arity={'K':1,'C':1,'W':3,'D':3,'U':3,'M':2,'T':1}.get(command)
            if arity is None or len(parts)!=arity+1:raise ValueError('Malformed review event: '+line)
            try:[int(v) for v in parts[1:]]
            except ValueError:raise ValueError('Review events need integers; use TYPE for text: '+line)
            expanded.append(line)
    return '\n'.join(expanded)

def scoped_text(records,region):
    if not isinstance(region,list) or len(region)!=4 or any(not isinstance(v,int) for v in region):raise ValueError('Invalid text verification region')
    x,y,w,h=region
    if w<=0 or h<=0:raise ValueError('Empty text verification region')
    return '\n'.join(value for tx,ty,value in records if x<=tx<x+w and y<=ty<y+h and 0<=tx<624 and 0<=ty<601)

def matches_expected_text(expected,actual):
    if re.fullmatch(r'[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?',expected):
        return bool(re.search(r'(?<![\w.+-])'+re.escape(expected)+r'(?![\w.])',actual))
    return expected in actual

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
    checks=[];layout=[]
    if any(any(line.strip().startswith(('B ','TYPE ','KEY ')) for line in s['events'].splitlines()) for s in scenarios):
        script=root/'layout.events';output=root/'layout.json';script.write_text('T 3\nS\n')
        p=subprocess.run([str(binary),'--kchat-smoke',str(script),str(output)],cwd=project,env=env,capture_output=True,text=True,timeout=20)
        if p.returncode or not output.exists():raise ValueError('Could not inspect real control layout: '+(p.stdout+p.stderr)[-1000:])
        layout=json.loads(output.read_text())[-1]['commands']
    for index,scenario in enumerate(scenarios):
        events=scenario['events']
        if not isinstance(events,str) or len(events)>4000:raise ValueError('Invalid event script')
        events=expand_events(events,layout)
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
                    x,y,value,r,g,b=args;draw.text((x,y),value,fill=(r,g,b));text.append((x,y,value))
                elif kind=='blit':
                    x,y,w,h,data=args
                    if len(data)!=w*h*6:raise ValueError('Pixel trace dimensions mismatch')
                    bitmap=Image.frombytes('RGB',(w,h),bytes.fromhex(data));image.paste(bitmap,(x,y));blits.append((x,y,w,h))
                    notes.append('Bitmap source at '+str((x,y,w,h))+' has '+str(len(bitmap.getcolors(maxcolors=w*h) or []))+' colors before later drawing commands.')
                else:raise ValueError('Unknown drawing command')
            images.append(image);texts.append(text);draw_notes.append('; '.join(notes) or 'No bitmap draw was recorded. Check actual calls, cache initialization, and matching blit dimensions.')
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
        actual=scoped_text(texts[-1],scenario.get('text_region',[0,0,624,601]))
        if expected and not matches_expected_text(expected,actual):raise ValueError('UI smoke '+scenario['name']+': expected visible text '+repr(expected)+' not found in the required text region; actual text: '+actual[:1000])
        for number,image in enumerate(images):image.save(root/(str(index)+'-'+str(number)+'.png'))
        checks.append({'name':scenario['name'],'passed':True,'changed':changed,'initial_colors':colors})
    return {'passed':True,'checks':checks,'scope':'Portable replay of real generated model, input callbacks and draw commands; not native Windows visual execution'}
