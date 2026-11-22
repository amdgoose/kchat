import contextlib,importlib.util,io,json,secrets,sys,tempfile,unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sequence_client as c
import video_dialogue as dialogue

class VideoReview(unittest.TestCase):
    def test_clean_reference_is_preserved_and_reused_at_every_continuation(self):
        import gradio_client,video_audio
        with tempfile.TemporaryDirectory() as temp:
            r=Path(temp);job=secrets.token_hex(16);folder=r/job;folder.mkdir();studio=r/'studio';(studio/'outputs').mkdir(parents=True)
            fixture=r/'video.mp4';fixture.write_bytes(b'owned generated fixture');seen=[]
            class Response:
                def done(self):return True
                def result(self):return [str(fixture)]
            class Client:
                def __init__(self,*a,**k):pass
                def submit(self,prompt,initial,previous,seed,key,*anchor,api_name):
                    i=int(key.rsplit('-',1)[1]);seen.append((i,api_name,anchor))
                    out=studio/'outputs'/('kchat-sequence-'+key);out.mkdir(exist_ok=True);(out/('retake-full.mp4' if i else 'first-full.mp4')).write_bytes(b'raw')
                    return Response()
            args={'directory':str(folder),'job':job,'duration':21,'prompt':'A presenter speaks naturally','seed':22,'audio_required':True,'dialogue_text':'Bonjour voici notre presentation. Le visage conserve ses details. La conversation continue maintenant.','dialogue_language':'fr'}
            def anchor(video,destination):destination.write_bytes(b'original clean frame')
            with patch.object(c,'STUDIO',studio),patch.object(c,'validate'),patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=1)),patch.object(c,'make_anchor',side_effect=anchor) as make,patch.object(video_audio,'validate'),patch.object(gradio_client,'Client',Client),patch.object(gradio_client,'handle_file',lambda x:x),patch.object(sys,'stdin',io.StringIO(json.dumps(args))),contextlib.redirect_stdout(io.StringIO()):c.main()
            self.assertEqual(make.call_count,1)
            self.assertEqual([x[1] for x in seen],['/sequence_segment','/sequence_segment_anchored','/sequence_segment_anchored'])
            self.assertEqual(seen[1][2],seen[2][2]);self.assertEqual((folder/'anchor.png').read_bytes(),b'original clean frame')
            manifest=json.loads((folder/'manifest.json').read_text());self.assertEqual(manifest['anchor_sha256'],c.digest(folder/'anchor.png'))
    def test_anchor_keeps_native_av_context_and_restores_the_pipeline(self):
        source=Path('/home/arnaud/Arnaud/AI/ltx25-studio/anchor_guidance.py');spec=importlib.util.spec_from_file_location('review_anchor',source);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        @dataclass(frozen=True)
        class Modality:conditionings:list
        captured={};audio=object()
        def stage(**kw):captured.update(kw);raise RuntimeError('owned inference failure')
        pipeline=SimpleNamespace(stage=stage,device='cpu',image_conditioner=lambda fn:fn('encoder'))
        def combine(**kw):captured['input']=kw['images'][0];return ['clean reference']
        with patch.dict(sys.modules,{'ltx_pipelines.utils.args':SimpleNamespace(ImageConditioningInput=lambda **kw:kw),'ltx_pipelines.utils.helpers':SimpleNamespace(combined_image_conditionings=combine)}):
            with self.assertRaisesRegex(RuntimeError,'owned inference'):
                with m.guide(pipeline,'original.png',1280,768,193,'bf16',None):pipeline.stage(video=Modality(['native prefix']),audio=audio)
        self.assertIs(pipeline.stage,stage);self.assertIs(captured['audio'],audio)
        self.assertEqual(captured['video'].conditionings,['native prefix','clean reference']);self.assertEqual(captured['input']['frame_idx'],192)
    def test_slower_native_speech_does_not_change_user_words(self):
        text='Bonjour, nous prenons le temps de parler avec une voix naturelle.'
        prompt=dialogue.continuation_prompt('Same person',text,'fr')
        self.assertIn(text,prompt);self.assertIn('150 to 170',prompt);self.assertIn('same speaker',prompt)
