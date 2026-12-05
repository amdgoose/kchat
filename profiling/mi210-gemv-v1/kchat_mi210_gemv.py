"""One-pass FP32 reduction for the large BF16 vocabulary GEMV only."""
import torch,triton as tr,triton.language as tl
@tr.jit
def kernel(X,W,Y,N:tl.constexpr,K:tl.constexpr,BN:tl.constexpr,BK:tl.constexpr):
 r=tl.program_id(0)*BN+tl.arange(0,BN);k=tl.arange(0,BK)
 x=tl.load(X+k,k<K,0).to(tl.float32)
 w=tl.load(W+r[:,None]*K+k[None,:],(r[:,None]<N)&(k[None,:]<K),0).to(tl.float32)
 y=tl.sum(w*x[None,:],1)
 tl.store(Y+r,y,r<N)
def direct(x,w,bn=4,warps=4):
 n,k=w.shape;o=torch.empty((1,n),device=x.device,dtype=x.dtype)
 kernel[(tr.cdiv(n,bn),)](x,w,o,n,k,bn,tr.next_power_of_2(k),num_warps=warps)
 return o
_SEEN=False
CONFIG={'bn':4,'warps':4}
def op(x:torch.Tensor,w:torch.Tensor)->torch.Tensor:
 global _SEEN
 if not _SEEN:print('KCHAT_MI210_GEMV_ACTIVE shape='+str(tuple(w.shape)),flush=True);_SEEN=True
 return direct(x,w,**CONFIG)
def fake(x:torch.Tensor,w:torch.Tensor)->torch.Tensor:return torch.empty((x.shape[0],w.shape[0]),device=x.device,dtype=x.dtype)
def register():
 from vllm.utils.torch_utils import direct_register_custom_op
 direct_register_custom_op('kchat_mi210_gemv',op,fake_impl=fake)
