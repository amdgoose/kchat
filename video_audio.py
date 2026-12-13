"""Audio-presence checks shared by the CPU broker and isolated LTX client."""

import re, subprocess


def levels(path, start=0, duration=None):
    command = ['ffmpeg', '-v', 'info', '-nostdin', '-ss', str(start), '-i', str(path)]
    if duration is not None:
        command.extend(['-t', str(duration)])
    check = subprocess.run(
        command + ['-vn', '-af', 'volumedetect', '-f', 'null', '-'],
        capture_output=True,
        text=True,
        check=True,
        timeout=45,
    )
    return {
        name: float(re.search(name + r':\s*(-?[\d.]+) dB', check.stderr).group(1))
        for name in ('mean_volume', 'max_volume')
    }


def validate(path, duration, required=True):
    overall = levels(path)
    parts = [levels(path, start, min(7, duration - start)) for start in range(0, duration, 7)]
    if required and any(p['max_volume'] < -60 or p['mean_volume'] < -75 for p in parts):
        raise ValueError('AUDIO_SILENT: generated audio is inaudible in a segment')
    return {'audio_levels': overall, 'segment_audio_levels': parts}
