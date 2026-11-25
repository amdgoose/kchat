"""Bounded LTX retake probe: preserve a second of motion AND sound as context.

This is an experimental inference path, not a guarantee of actor/voice identity.
"""
import json,subprocess
from pathlib import Path

FPS=24
PREFIX=25
NEW=168

def command(args,timeout=90):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout)

def metadata(path):
    result=command(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)])
    return json.loads(result.stdout)

def prepare(source,directory):
    source=Path(source);directory=Path(directory)
    if not source.is_file() or source.stat().st_size>200_000_000:raise ValueError('Source video missing or larger than 200 MB')
    info=metadata(source);video=next(s for s in info['streams'] if s['codec_type']=='video')
    duration=float(video.get('duration') or info['format']['duration'])
    if not 1.1<=duration<=120:raise ValueError('Source duration must be 1.1–120 seconds')
    if int(video['width'])>4096 or int(video['height'])>4096:raise ValueError('Source dimensions too large')
    has_audio=any(s['codec_type']=='audio' for s in info['streams'])
    tail_start=max(0,int(round(duration*FPS))-PREFIX)
    out=directory/'retake-input.mp4'
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-i',str(source)]
    if not has_audio:cmd+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
    # Select by frame number for video and the same time offset for audio.
    width,height=int(video['width']),int(video['height'])
    if (width,height) not in ((640,384),(1280,768)):raise ValueError('Use a canonical LTX landscape canvas; preserve the final crop separately')
    vf=f'fps={FPS},setsar=1,trim=start_frame={tail_start},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop={NEW}'
    af=f'atrim=start={tail_start/FPS},asetpts=PTS-STARTPTS,apad,atrim=duration={(PREFIX+NEW)/FPS},aresample=48000'
    cmd+=['-map','0:v:0','-map','0:a:0' if has_audio else '1:a:0','-vf',vf,'-af',af,'-frames:v',str(PREFIX+NEW),'-c:v','libx264','-preset','fast','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-ar','48000',str(out)]
    command(cmd)
    return out

def trim_result(source,target):
    command(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-i',str(source),'-vf',f'trim=start_frame={PREFIX},setpts=PTS-STARTPTS','-af',f'atrim=start={PREFIX/FPS},asetpts=PTS-STARTPTS','-frames:v',str(NEW),'-t','7','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-ar','48000',str(target)])

def last_frame(source,target):
    """Use the actual final frame of this canonical predecessor, never clip one."""
    info=metadata(source);video=next(s for s in info['streams'] if s['codec_type']=='video')
    if int(video['nb_frames'])!=NEW or video['avg_frame_rate']!='24/1':raise ValueError('A canonical seven-second predecessor is required')
    command(['ffmpeg','-v','error','-nostdin','-y','-i',str(source),'-vf',f'select=eq(n\\,{NEW-1})','-frames:v','1',str(target)])
    if not Path(target).is_file():raise ValueError('The final predecessor frame is unavailable')
