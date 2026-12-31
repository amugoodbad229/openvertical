"""How much every cell of an ovrans solution adds to the error of a force (goal-oriented error estimate).

    adj = ovadjoint.Adjoint(gpu)                 # gpu: a converged ovrans.GPU
    share, total = adj.error([0, 0, 1])          # error share per cell and in all, as a force coefficient

The transposed first-order Jacobian (upwind fluxes, frozen eddy viscosity) gives the influence of every cell on the
force on the monitored walls. It weighs the numerical smoothing of the second-order fluxes, which causes most of the
force error of finite volumes (Dwight, J. Comput. Phys. 2008, doi 10.1016/j.jcp.2007.09.020).
shortcut: errors of the turbulence equation and of the viscous fluxes are not seen, add them if wall friction is the goal.
"""
import numpy as np

if __package__:
    from . import ovrans
else:
    import ovrans

KERNELS = r"""
typedef struct { float3 u; float un,c,H; } Dir;
inline Dir dir_(State v,float3 n){ Dir d; d.u=convert_float3(v.s123); d.un=dot(d.u,n); d.c=sqrt((float)(G*v.s4/v.s0)); d.H=(float)(G_OVER_GM1*v.s4/v.s0)+0.5f*dot(d.u,d.u); return d; }
inline StateF Pt(Dir d,float s){ return (float)GM1*s*(StateF)(0.5f*dot(d.u,d.u),-d.u,1.f,0.f,0.f,0.f); }
inline StateF Nt(Dir d,float3 n,float s){ return s*(StateF)(-d.un,n,0.f,0.f,0.f,0.f); }
// (A + |A|)/2 transposed times w; central = 0 leaves |A|/2
inline StateF up_t(Dir d,float3 n,StateF w,float central){
    float a=w.s0+dot(d.u,w.s123)+d.H*w.s4, b=dot(n,w.s123)+d.un*w.s4;
    float l0=fmax(fabs(d.un),FLOOR*d.c), lp=fabs(d.un+d.c), lm=fabs(d.un-d.c);
    float a2=0.5f*(lp+lm)-l0, a1=0.5f*(lp-lm);
    StateF r=(central*d.un+l0)*w+Nt(d,n,central*a+a1*a/d.c+a2*b)+Pt(d,central*b+a2*a/(d.c*d.c)+a1*b/d.c);
    r.s567=0.f; return 0.5f*r;
}
// one face of A^T psi: own part for w = psi_i - psi_j; walls: pressure and friction only
inline StateF face_t(Dir d,int j,float3 n,float K,StateF w){
    StateF r;
    if(WALL(j)||j==-4){ r=Pt(d,dot(n,w.s123)); if(WALL(j)) r.s123+=K*w.s123; return r; }
    r=up_t(d,n,w,1.f); if(j>=0) r.s1234+=K*w.s1234; return r;
}
inline float K_(State v,State r,int j,float dn,real4 ei,real4 ej,real nu,real suth){
    return (float)(j>=0?0.5*(mu(v,nu,suth)+mu(r,nu,suth)+ei.x+ej.x):mu(v,nu,suth))/((float)v.s0*dn);
}
kernel void adj_diag(global State *q,global int *ptr,global int *nb,global real4 *nm,global real4 *ds,global real4 *eddy,
 global float *inv,global StateF *b,real nu,real suth,float gx,float gy,float gz,int count){
    int i=get_global_id(0); if(i>=count) return;
    float m[5][10]; for(int r=0;r<5;r++)for(int c=0;c<10;c++)m[r][c]=(c==r+5)?1.f:0.f;
    State v=prim(q[i]); StateF g=0.f;
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f]; float3 n=convert_float3(nm[f].xyz); float A=(float)nm[f].w; Dir d=dir_(v,n);
        float K=K_(v,j>=0?prim(q[j]):v,j,(float)ds[f].w,eddy[i],eddy[j>=0?j:i],nu,suth);
        for(int c=0;c<5;c++){
            StateF e=(StateF)(c==0,c==1,c==2,c==3,c==4,0,0,0), r=A*face_t(d,j,n,K,e);
            m[0][c]+=r.s0; m[1][c]+=r.s1; m[2][c]+=r.s2; m[3][c]+=r.s3; m[4][c]+=r.s4;
        }
        if(j==-3) g+=A*face_t(d,j,n,K,(StateF)(0.f,gx,gy,gz,0.f,0.f,0.f,0.f));
    }
    b[i]=g;
    for(int k=0;k<5;k++){
        int p=k; for(int r=k+1;r<5;r++) if(fabs(m[r][k])>fabs(m[p][k])) p=r;
        for(int c=0;c<10;c++){ float t=m[k][c]; m[k][c]=m[p][c]; m[p][c]=t; }
        float s=1.f/m[k][k]; for(int c=0;c<10;c++) m[k][c]*=s;
        for(int r=0;r<5;r++) if(r!=k){ float t=m[r][k]; for(int c=0;c<10;c++) m[r][c]-=t*m[k][c]; }
    }
    for(int r=0;r<5;r++)for(int c=0;c<5;c++) inv[25*i+5*r+c]=m[r][c+5];
}
kernel void adj_prec(global float *inv,global StateF *x,global StateF *y,int count){
    int i=get_global_id(0); if(i>=count) return;
    float v[5]={x[i].s0,x[i].s1,x[i].s2,x[i].s3,x[i].s4},o[5];
    for(int r=0;r<5;r++){ o[r]=0; for(int c=0;c<5;c++) o[r]+=inv[25*i+5*r+c]*v[c]; }
    y[i]=(StateF)(o[0],o[1],o[2],o[3],o[4],0.f,0.f,0.f);
}
kernel void adj_mul(global State *q,global int *ptr,global int *nb,global real4 *nm,global real4 *ds,global real4 *eddy,
 global StateF *x,global StateF *y,real nu,real suth,int count){
    int i=get_global_id(0); if(i>=count) return;
    State v=prim(q[i]); StateF s=0.f;
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f]; float3 n=convert_float3(nm[f].xyz);
        float K=K_(v,j>=0?prim(q[j]):v,j,(float)ds[f].w,eddy[i],eddy[j>=0?j:i],nu,suth);
        s+=(float)nm[f].w*face_t(dir_(v,n),j,n,K,j>=0?x[i]-x[j]:x[i]);
    }
    y[i]=s;
}
// share of the cell: half of (psi_i - psi_j) . |A|/2 (q_right - q_left) of each face with the solver's own reconstruction
kernel void adj_error(global State *q,global int *ptr,global int *nb,global real4 *nm,global real4 *ds,global float4 *skew,
 global float4 *grad,global float8 *lim,global StateF *psi,global float *out,int count){
    int i=get_global_id(0); if(i>=count) return;
    State l=prim(q[i]); float s=0.f;
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f]; if(j<0) continue;
        State r=prim(q[j]), hop=0.5*(r-l); real3 sk=(real3)(skew[f].x,skew[f].y,skew[f].z), ri=0.5*ds[f].xyz+sk, rj=ri-ds[f].xyz;
        real theta=1.-shock(l.s4,r.s4);
        State a=side(l,slope(grad,lim,i,ri,sk,hop),theta), b=side(r,slope(grad,lim,j,rj,sk,-hop),theta);
        float3 n=convert_float3(nm[f].xyz);
        StateF t=up_t(dir_(0.5*(l+r),n),n,psi[i]-psi[j],0.f), d=convert_float8(cons(b)-cons(a));
        s-=0.5f*(float)nm[f].w*(dot(t.s0123,d.s0123)+t.s4*d.s4);
    }
    out[i]=s;
}
"""

class Adjoint:
    """uses the work vectors of the solver; its state stays as it is, so the solver can go on afterwards"""

    def __init__(self, gpu):
        import pyopencl as cl

        if not gpu.mixed:
            raise ValueError("The error estimate needs precision='mixed'")
        self.g, self.cl = gpu, cl
        self.inv = cl.Buffer(gpu.queue.context, cl.mem_flags.READ_WRITE, gpu.n * 100)
        gpu.evaluate()

    def _build(self, floor):
        case, g = self.g.case, self.g
        opts = [f"-DG={float(case.gamma):.17g}", f"-DPR={float(case.prandtl):.17g}", f"-DPRT={float(case.prandtl_t):.17g}",
                "-DMIXED", "-cl-single-precision-constant", f"-DFLOOR={floor}f"]
        prog = self.cl.Program(g.queue.context, ovrans.SOURCE + KERNELS).build(options=opts)
        for k in ("adj_diag", "adj_prec", "adj_mul", "adj_error"):
            g.kernels[k], g.workgroups[k] = getattr(prog, k), 64

    def error(self, direction, tol=1e-3, most=4000):
        """error share of every cell and their sum, for the force along direction, as a force coefficient"""
        g, c = self.g, self.g.case
        run, geo = g._run, (g.qf, g.ptr, g.nb, g.nm, g.ds, g.eddy)
        psi, b, y, v = g.dx, g.tmp, g.rhs, g.mon
        zero = lambda a: self.cl.enqueue_fill_buffer(g.queue, a, np.float32(0), 0, a.size)
        for floor in (0.1, 0.2, 0.4):                                                             # separated flow can need more smoothing here
            self._build(floor)
            run("adj_diag", *geo, self.inv, b, *g.props[:2], *np.float32(direction))
            zero(psi)
            least = np.inf
            for k in range(1, most + 1):
                run("adj_mul", *geo, psi, v, *g.props[:2])
                run("flow_axpy", v, b, np.float32(-1))
                run("adj_prec", self.inv, v, y)
                run("flow_axpy", psi, y, np.float32(-0.8))
                if k % 25:
                    continue
                change, size = g._dot5(y, y) ** 0.5, g._dot5(psi, psi) ** 0.5
                if change < tol * size or not change < 20 * least:
                    break
                least = min(least, change)
            self.sweeps, self.left, self.floor = k, change / size, floor
            if self.left < tol:
                break
        else:
            raise RuntimeError(f"The influence of the cells did not converge ({self.left:.1e} left)")
        run("adj_error", g.qf, g.ptr, g.nb, g.nm, g.ds, g.skew, g.grad, g.lim, psi, y)
        out = np.empty(g.n, np.float32)
        g.copy(out, y)
        out *= 1 / (0.5 * c.mach**2 * c.area / c.length**2)
        return out, float(out.sum(dtype=float))
