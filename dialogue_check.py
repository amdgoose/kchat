"""Blind CPU ASR; never feed the expected sentence to the recognizer."""

import json, os, sys, subprocess
from pathlib import Path

os.environ['HIP_VISIBLE_DEVICES'] = ''
os.environ['CUDA_VISIBLE_DEVICES'] = ''
from video_dialogue import compare
import video_requests


def main():
    spec = json.load(sys.stdin)
    if '--turbo' in sys.argv:
        import torch, whisper

        torch.set_num_threads(4)
        cached = Path.home() / '.cache/whisper/large-v3-turbo.pt'
        if not cached.is_file():
            raise ValueError('Local ASR fallback is unavailable')
        model = whisper.load_model(str(cached), device='cpu')
        raw = model.transcribe(
            spec['audio'],
            language=spec['language'],
            task='transcribe',
            fp16=False,
            temperature=0,
            word_timestamps=True,
            condition_on_previous_text=False,
        )
        speech = [{'text': s['text'], 'words': s.get('words', [])} for s in raw['segments']]
    else:
        from faster_whisper import WhisperModel

        model = WhisperModel(
            'small', device='cpu', compute_type='int8', cpu_threads=4, num_workers=1, local_files_only=True
        )
        segments, _ = model.transcribe(
            spec['audio'], language=spec['language'], beam_size=5, word_timestamps=True, vad_filter=False
        )
        speech = [
            {'text': s.text, 'words': [{'word': w.word, 'start': w.start, 'end': w.end} for w in s.words or []]}
            for s in segments
        ]
    heard = ' '.join(s['text'].strip() for s in speech)
    result = {
        'transcript': heard,
        'speech': speech,
        'method': 'Whisper large-v3-turbo CPU' if '--turbo' in sys.argv else 'faster-whisper small CPU int8',
        'blind': True,
    }
    if not spec.get('transcribe_only'):
        result.update(compare(spec['text'], heard))
        result['match'] = 'words' if result['ok'] else None
        if not result['ok'] and spec['language'] in ('fr', 'en'):
            phonemes = subprocess.run(
                [
                    '/home/arnaud/miniconda3/envs/coqui/bin/python',
                    str(Path(__file__).with_name('dialogue_phonemes.py')),
                ],
                input=json.dumps({'text': spec['text'], 'heard': heard, 'language': spec['language']}),
                text=True,
                capture_output=True,
                timeout=25,
            )
            if phonemes.returncode == 0:
                result['phoneme_check'] = json.loads(phonemes.stdout)
                if result['phoneme_check']['ok']:
                    result.update(ok=True, match='exact_phonemes')
        if not result['ok'] and '--turbo' not in sys.argv:
            fallback_spec = {**spec, 'report': str(Path(spec['report']).with_suffix('.turbo.json'))}
            fallback = subprocess.run(
                ['/home/arnaud/Arnaud/AI/whisper/.venv/bin/python', __file__, '--turbo'],
                input=json.dumps(fallback_spec),
                text=True,
                capture_output=True,
                timeout=video_requests.speech_timeout(spec.get('duration', 14)) - 60,
            )
            if fallback.returncode in (0, 2) and Path(fallback_spec['report']).is_file():
                result['fallback'] = json.loads(Path(fallback_spec['report']).read_text())
                result.update(
                    ok=result['fallback']['ok'],
                    match='turbo_' + result['fallback']['match'] if result['fallback']['ok'] else None,
                )
    else:
        result['ok'] = True
    Path(spec['report']).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps({'ok': result['ok']}))
    if not result['ok']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
