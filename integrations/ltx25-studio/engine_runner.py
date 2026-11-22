"""Official LTX pipeline with a local ROCm-safe SDR video export adapter."""
from video_export import encode_video
from ltx_pipelines import distilled

if __name__ == '__main__':
    distilled.encode_video = encode_video
    distilled.main()
