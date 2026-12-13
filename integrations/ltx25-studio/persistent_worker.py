"""Private stdin/stdout RPC worker; no listening socket or external endpoint."""
import gc
import json
import os
from pathlib import Path
import sys
import time
import traceback


def main():
    control = os.fdopen(os.dup(sys.stdout.fileno()), 'w', buffering=1)
    boot_log = os.dup(sys.stderr.fileno())
    pipeline = parser = resident = registry = None
    from resident_runtime import PipelineBank, Cancellation, JobCancelled
    bank=PipelineBank()
    for line in sys.stdin:
        request = json.loads(line)
        started = time.monotonic()
        response = {'id':request['id'], 'code':1, 'worker_pid':os.getpid()}
        cancellation=Cancellation(request.get('cancel_path'))
        result=None
        with open(request['log'], 'a', buffering=1) as log:
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
            try:
                import logging
                import torch
                from ltx_pipelines import distilled as d
                from video_export import encode_video
                from resident_weights import CPUWeightRegistry, ResidentWeights
                logging.basicConfig(level=logging.INFO)
                if resident is None:
                    resident = ResidentWeights()
                    resident.install()
                resident.cancel_check=cancellation.check
                argv = list(request['argv'])
                anchor_image=None
                continuity_anchor=None
                if '--kchat-continuity-anchor' in argv:
                    index=argv.index('--kchat-continuity-anchor');continuity_anchor=argv[index+1];del argv[index:index+2]
                if '--kchat-anchor-image' in argv:
                    index=argv.index('--kchat-anchor-image');anchor_image=argv[index+1];del argv[index:index+2]
                retake_source = None
                if '--kchat-retake-source' in argv:
                    index=argv.index('--kchat-retake-source')
                    retake_source=argv[index+1]
                    del argv[index:index+2]
                sys.argv = [sys.argv[0], *argv]
                parser = d.add_generated_keyframes_arg(d.default_2_stage_distilled_arg_parser(params=d.resolve_cli_params(distilled=True), supports_auto_duration=True))
                args = parser.parse_args(argv)
                if args.offload_mode.value != 'cpu':
                    raise ValueError('The resident worker requires CPU RAM offload')
                # Conservative invalidation: retain only one exact model profile.
                job_flags = {'--prompt':1,'--seed':1,'--width':1,'--height':1,'--num-frames':1,'--frame-rate':1,'--output-path':1,'--image':3}
                flags = []
                i = 0
                while i < len(argv):
                    if argv[i] in job_flags:
                        i += job_flags[argv[i]] + 1
                    else:
                        flags.append(argv[i]); i += 1
                revisions = tuple((p, Path(p).stat().st_size, Path(p).stat().st_mtime_ns) for p in flags if Path(p).is_file())
                profile=(tuple(flags),revisions)
                registry=bank.registry(profile,CPUWeightRegistry)
                mode='retake' if retake_source else 'generate'
                def make_pipeline():
                    extra={'spatial_upsampler_path':args.spatial_upsampler_path}
                    pipeline_class=d.DistilledPipeline
                    if retake_source:
                        from ltx_pipelines import retake as retake_module
                        from functools import partial
                        if not hasattr(retake_module,'_kchat_video_latent_from_file'):
                            retake_module._kchat_video_latent_from_file=retake_module.video_latent_from_file
                        retake_module.video_latent_from_file=partial(retake_module._kchat_video_latent_from_file,max_duration=25/24)
                        pipeline_class=retake_module.RetakePipeline
                        extra={'distilled':True}
                    return pipeline_class(model_paths=args.model_paths, **extra,
                        loras=tuple(args.lora) if args.lora else (), quantization=args.quantization,
                        compilation_config=args.compile, offload_mode=args.offload_mode,
                        registry=registry, prompt_enhancer_gemma_root=args.prompt_enhancer_gemma_root,
                        diffvae_optimization=args.diffvae_optimization)
                pipeline,reused=bank.pipeline(mode,profile,make_pipeline)
                cancellation.check()
                hdr = d.resolve_hdr_color_space(images=args.images, hdr=args.hdr)
                with torch.inference_mode():
                    common=dict(prompt=args.prompt,seed=args.seed,vae_dtype=d.vae_dtype_for_hdr(hdr,torch.bfloat16),color_space=hdr,
                        enhance_prompt=args.enhance_prompt,enhance_static_cache=args.enhance_static_cache,tiling_config=d.AUTO_TILING)
                    if retake_source:
                        from anchor_guidance import guide
                        guidance={'frame_idx':25,'strength':1.0} if continuity_anchor else {}
                        with guide(pipeline,continuity_anchor or anchor_image,args.width,args.height,193,torch.bfloat16,hdr,**guidance):
                            result=pipeline(video_path=retake_source,start_time=25/24,end_time=193/24,
                                regenerate_video=True,regenerate_audio=True,**common)
                    else:
                        result = pipeline(height=args.height,width=args.width,num_frames=args.num_frames,
                            frame_rate=args.frame_rate,images=args.images,generated_keyframes=args.num_generated_keyframes,**common)
                    cancellation.check()
                    encode_video(video=result.video, fps=args.frame_rate, audio=result.audio,
                        output_path=args.output_path,
                        video_chunks_number=d.get_video_chunks_number(result.num_frames, result.tiling_config), color_space=hdr)
                del result
                gc.collect()
                torch.cuda.synchronize()
                torch.cuda.empty_cache()
                response.update(code=0, pipeline_reused=reused, cache=resident.stats(),
                    weight_hits=registry.weight_hits, weight_misses=registry.weight_misses,
                    registry_cache=registry.stats(),resident_bank=bank.stats(),worker_reusable=True,
                    gpu_allocated_bytes=torch.cuda.memory_allocated(),
                    gpu_reserved_bytes=torch.cuda.memory_reserved(), seconds=round(time.monotonic()-started,3))
            except JobCancelled:
                torch.cuda.synchronize()
                result=None
                gc.collect()
                torch.cuda.empty_cache()
                response.update(code=130,cancelled=True,worker_reusable=True,cache=resident.stats(),resident_bank=bank.stats(),seconds=round(time.monotonic()-started,3))
            except BaseException:
                traceback.print_exc()
            finally:
                sys.stdout.flush(); sys.stderr.flush()
                os.dup2(boot_log, 1); os.dup2(boot_log, 2)
        control.write(json.dumps(response)+'\n')
        if response['code'] and not response.get('worker_reusable'):
            # Do not reuse a potentially poisoned CUDA context or partial cache.
            return


if __name__ == '__main__':
    main()
