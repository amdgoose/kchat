"""Original-image keyframe guidance in native LTX Retake, without replacing AV context."""
from contextlib import contextmanager
from dataclasses import replace

@contextmanager
def guide(pipeline,path,width,height,frames,dtype,color_space,*,frame_idx=None,strength=.75):
    if not path:
        yield
        return
    from ltx_pipelines.utils.args import ImageConditioningInput
    from ltx_pipelines.utils.helpers import combined_image_conditionings
    # Use the original clean image throughout the chain. A soft final keyframe
    # guides detail/identity; native Retake still preserves the preceding AV prefix.
    conditions=pipeline.image_conditioner(lambda enc:combined_image_conditionings(
        images=[ImageConditioningInput(path=path,frame_idx=frames-1 if frame_idx is None else frame_idx,strength=strength,crf=0)],
        height=height,width=width,video_encoder=enc,dtype=dtype,device=pipeline.device,color_space=color_space))
    stage=pipeline.stage
    def anchored(**kwargs):
        spec=kwargs['video'];kwargs['video']=replace(spec,conditionings=[*spec.conditionings,*conditions])
        return stage(**kwargs)
    pipeline.stage=anchored
    try:yield
    finally:pipeline.stage=stage
