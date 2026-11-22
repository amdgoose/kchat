"""Local paths and validated command construction (no network on import)."""
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / 'models'
OUTPUTS = ROOT / 'outputs'
REPO = 'Lightricks/LTX-2.5'
FILES = {
    '--transformer-path': 'diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors',
    '--text-encoder-path': 'text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors',
    '--video-vae-path': 'vae/ltx-2.5-video-vae-conv-bf16.safetensors',
    '--audio-vae-path': 'vae/ltx-2.5-audio-vae-bf16.safetensors',
    '--spatial-upsampler-path': 'latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors',
}
# Exact sizes are obtained from HF metadata during installation and saved separately.
RESOLUTIONS = {'Paysage · 640 × 384': (640, 384), 'Portrait · 384 × 640': (384, 640),
               'Carré · 512 × 512': (512, 512), 'Test rapide · 256 × 256': (256, 256),
               'HD · 1280 × 768': (1280, 768)}

def inference_settings():
    """Validated server settings, shared by the UI and KChat API."""
    offload = os.environ.get('LTX_OFFLOAD_MODE', 'disk').strip().lower()
    quantization = os.environ.get('LTX_QUANTIZATION', 'none').strip().lower()
    if offload not in ('disk', 'cpu', 'none'):
        raise ValueError('LTX_OFFLOAD_MODE must be disk, cpu or none.')
    if quantization not in ('none', 'fp8-cast'):
        raise ValueError('LTX_QUANTIZATION must be none or fp8-cast.')
    return offload, quantization

def missing_models():
    import json
    manifest = MODELS / 'manifest.json'
    sizes = json.loads(manifest.read_text()) if manifest.exists() else {}
    return [name for name in FILES.values() if not (MODELS / name).is_file()
            or name not in sizes or (MODELS / name).stat().st_size != sizes[name]]

def build_command(prompt, image, resolution, frames, fps, seed, strength, output):
    offload, quantization = inference_settings()
    if not prompt.strip() and not image:
        raise ValueError('Écris un prompt ou ajoute une image.')
    if resolution not in RESOLUTIONS:
        raise ValueError('Résolution inconnue.')
    frames, fps, seed = int(frames), int(fps), int(seed)
    if frames < 9 or frames > 241 or frames % 8 != 1:
        raise ValueError('Le nombre d’images doit être compris entre 9 et 241 et égal à 8n + 1.')
    if fps not in (24, 25, 30) or not 0 <= seed < 2**32 or not 0 <= float(strength) <= 1:
        raise ValueError('Paramètres hors limites.')
    width, height = RESOLUTIONS[resolution]
    prompt = prompt.strip() or 'The scene comes to life with gentle natural movement. Slow cinematic camera movement, consistent subject and lighting.'
    cmd = [sys.executable, '-u', str(ROOT / 'engine_runner.py')]
    for flag, name in FILES.items():
        cmd.extend([flag, str(MODELS / name)])
    cmd.extend(['--prompt', prompt, '--width', str(width), '--height', str(height),
                '--num-frames', str(frames), '--frame-rate', str(fps), '--seed', str(seed),
                '--offload', offload, '--output-path', str(output)])
    if quantization != 'none':
        cmd.extend(['--quantization', quantization])
    if image:
        if not Path(image).is_file():
            raise ValueError('Image introuvable.')
        cmd.extend(['--image', str(image), '0', str(float(strength))])
    return cmd, prompt
