"""Stable SDR export: normalize decoded RGB on CPU before FFmpeg conversion.

Avoid batched BF16 GPU RGB-to-YUV conversion, which corrupts later frames
on the installed ROCm stack. Keep LTX audio muxing and streaming behavior.
"""
import torch
from ltx_core.color.yuv import rgb_uint8_converter_
from ltx_pipelines.utils.media_io import encode_video as _encode_video


def encode_video(*, video, **kwargs):
    if kwargs.get('color_space') is not None:
        return _encode_video(video=video, **kwargs)
    chunks = iter([video]) if isinstance(video, torch.Tensor) else iter(video)

    def cpu_rgb():
        for chunk in chunks:
            # Own storage: RGB converter performs in-place scaling.
            yield chunk.detach().to(device='cpu', dtype=torch.float32, copy=True).contiguous()

    kwargs['frame_converter'] = rgb_uint8_converter_
    return _encode_video(video=cpu_rgb(), **kwargs)
