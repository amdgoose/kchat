import hashlib, json, time
from pathlib import Path
from huggingface_hub import HfApi, hf_hub_download

r = Path(__file__).parent
repo = 'ggml-org/Inkling-2-Mini-GGUF'
name = 'Inkling-2-Mini-IQ4_NL.gguf'
info = HfApi().model_info(repo, files_metadata=True)
revision = info.sha
entry = next(x for x in info.siblings if x.rfilename == name)
expected = entry.lfs.sha256
print('Downloading', name, 'bytes', entry.size, 'revision', revision, flush=True)
start = time.time()
path = Path(hf_hub_download(repo, filename=name, revision=revision, local_dir=r / 'weights'))
digest = hashlib.file_digest(path.open('rb'), 'sha256').hexdigest()
assert digest == expected
receipt = {
    'repo': repo,
    'revision': revision,
    'file': name,
    'size': path.stat().st_size,
    'sha256': digest,
    'seconds': time.time() - start,
}
(r / 'weights-receipt.json').write_text(json.dumps(receipt, indent=2))
print(json.dumps(receipt))
