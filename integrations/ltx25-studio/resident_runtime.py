"""Private request lifecycle and non-evicting pipeline/weight ownership."""
from pathlib import Path

class JobCancelled(Exception):
    pass

class Cancellation:
    def __init__(self,path):self.path=Path(path) if path else None
    def check(self):
        if self.path and self.path.exists():raise JobCancelled('Generation cancelled; resident weights retained')

class PipelineBank:
    def __init__(self):self.pipelines={};self.registries={}
    def registry(self,profile,factory):
        if profile not in self.registries:self.registries[profile]=factory()
        return self.registries[profile]
    def pipeline(self,mode,profile,factory):
        key=(mode,profile)
        if key in self.pipelines:return self.pipelines[key],True
        pipeline=factory();self.pipelines[key]=pipeline;return pipeline,False
    def stats(self):return {'pipelines':len(self.pipelines),'weight_profiles':len(self.registries)}
