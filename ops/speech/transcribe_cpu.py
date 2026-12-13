"""Local Whisper worker, isolated from Hermes' managed Python ABI."""

import argparse, fcntl, os, sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--language', default='auto')
    parser.add_argument('--model', default='small', choices=['tiny', 'base', 'small', 'medium', 'large-v3', 'turbo'])
    args = parser.parse_args()
    source = Path(args.input)
    target = Path(args.output)
    if not source.is_file() or not 0 < source.stat().st_size <= 100 * 1024 * 1024:
        raise ValueError('Fichier audio vide, absent ou trop volumineux.')
    # No accelerator selection or download: use only the existing local cache.
    os.environ['OMP_NUM_THREADS'] = '4'
    os.environ['HF_HUB_OFFLINE'] = '1'
    lock = Path('/home/arnaud/HERMES/kchat-data/stt-cpu.lock')
    with lock.open('a') as handle:
        lock.chmod(0o600)
        fcntl.flock(handle, fcntl.LOCK_EX)
        from faster_whisper import WhisperModel

        model = WhisperModel(
            args.model, device='cpu', compute_type='int8', cpu_threads=4, num_workers=1, local_files_only=True
        )
        segments, _ = model.transcribe(
            str(source),
            language=None if args.language in ('auto', '') else args.language,
            beam_size=5,
            vad_filter=True,
            vad_parameters={'threshold': 0.25, 'speech_pad_ms': 700},
            condition_on_previous_text=False,
            compression_ratio_threshold=2.4,
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
        )
        text = ' '.join(segment.text.strip() for segment in segments).strip()
        if not text:
            raise ValueError('Aucune parole intelligible détectée. Réenvoie le vocal ou écris la demande.')
        target.write_text(text + '\n', encoding='utf-8')
        target.chmod(0o600)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print('Transcription CPU : ' + str(error), file=sys.stderr)
        sys.exit(1)
