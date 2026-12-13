import av
import numpy as np
import torch
from video_export import encode_video


def test_multichunk_video_preserves_each_frame_and_input(tmp_path):
    # Planar/non-contiguous BF16 chunks match the decoder's layout. More than
    # nine frames and two chunks cover the path the initial smoke test missed.
    n,h,w=81,48,64
    rgb=torch.empty((3,n,h,w),dtype=torch.bfloat16)
    for i in range(n):
        rgb[0,i].fill_(.15 + .5*i/(n-1))
        rgb[1,i].fill_(.35)
        rgb[2,i].fill_(.65-.4*i/(n-1))
    frames=rgb.permute(1,2,3,0)
    before=frames.clone()
    target=tmp_path/'test.mp4'
    encode_video(video=iter([frames[:48],frames[48:]]),fps=24,audio=None,output_path=str(target),video_chunks_number=2)
    assert torch.equal(frames,before)
    with av.open(str(target)) as container:
        decoded=np.stack([f.to_ndarray(format='rgb24') for f in container.decode(video=0)])
    expected=(before.float()*255).byte().numpy()
    assert decoded.shape == (n,h,w,3)
    per_frame_error=np.abs(decoded.astype(float)-expected.astype(float)).mean((1,2,3))
    assert per_frame_error.max()<5
