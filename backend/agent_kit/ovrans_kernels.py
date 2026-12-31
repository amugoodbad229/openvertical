"""OpenCL C kernels for the OpenVertical 3D GPU finite-volume RANS backend.

State, fluxes and residual sums use FP64. Gradients, face skew offsets, slope
limiters and multigrid corrections use FP32. Accuracy must be checked for
each case. MUSCL reconstruction applies to density, velocity and pressure.
SPLIT is for cards without FP64 (Apple M, many Intel): the state is a pair of
FP32 numbers, value and rest, which together hold about 48 bits.
"""

SOURCE = r"""
#ifdef SPLIT
#define double fp64_is_not_there    // any FP64 left in the source stops the build, on every card
#else
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#endif
#ifndef G
#define G 1.4
#endif
#ifndef PR
#define PR 0.72
#endif
#ifndef PRT
#define PRT 0.9
#endif
#define GM1 (G - 1.0)
#define INV_GM1 (1.0 / (G - 1.0))
#define G_OVER_GM1 (G / (G - 1.0))
#define P0 (1.0 / G)
#define WALL(j) ((j)==-2 || (j)==-3)
#ifdef MIXED
typedef float real; typedef float3 real3; typedef float4 real4; typedef float8 real8;
#define DET_MIN 1e-6f
#else
typedef double real; typedef double3 real3; typedef double4 real4; typedef double8 real8;
#define DET_MIN 1e-14
#endif
typedef real8 State;
typedef float8 StateF;
inline real sq(real a){return a*a;}
inline float venkat(float dmax, float dv, float eps2){
    if(fabs(dv) <= 1e-12f) return 1.0f;
    float dm = dmax;
    float num = dm*dm + eps2 + 2.0f*dm*dv;
    float den = dm*dm + 2.0f*dv*dv + dm*dv + eps2;
    return clamp(num / fmax(den, 1e-30f), 0.0f, 1.0f);
}
// Solve 3x3 symmetric linear system A * g = b (inverse-distance weighted least squares).
inline int solve3x3(real a00,real a01,real a02,real a11,real a12,real a22,
                    real3 b, real3 *out){
    real c00 = a11*a22 - a12*a12;
    real c01 = a02*a12 - a01*a22;
    real c02 = a01*a12 - a02*a11;
    real c11 = a00*a22 - a02*a02;
    real c12 = a01*a02 - a00*a12;
    real c22 = a00*a11 - a01*a01;
    real det = a00*c00 + a01*c01 + a02*c02;
    real tr = a00 + a11 + a22;
    if(fabs(det) <= DET_MIN * tr * tr * tr) return 0;
    real inv = 1.0 / det;
    *out = (real3)(
        inv * (c00*b.x + c01*b.y + c02*b.z),
        inv * (c01*b.x + c11*b.y + c12*b.z),
        inv * (c02*b.x + c12*b.y + c22*b.z)
    );
    return 1;
}
inline State prim(State q){
    real3 u=q.s123/q.s0;
    return (State)(q.s0,u,GM1*(q.s4-0.5*dot(q.s123,u)),q.s56/q.s0,0.);
}
inline State cons(State v){
    return (State)(v.s0,v.s0*v.s123,INV_GM1*v.s4+0.5*v.s0*dot(v.s123,v.s123),v.s0*v.s56,0.);
}
inline State flux(State v,real3 n){
    real un=dot(v.s123,n);
    State f=un*cons(v);
    f.s123+=(v.s4-P0)*n; f.s4+=v.s4*un;
    return f;
}
// Enthalpy-preserving normal LLF for shock stabilization without smearing tangential BL shear.
inline State normal_llf(State l,State r,real3 n,real wave){
    real ul=dot(l.s123,n),ur=dot(r.s123,n);
    real ml=0.5*l.s0*(ul+wave),mr=0.5*r.s0*(ur-wave);
    real mass=ml+mr;
    real3 ut=mass>=0.?l.s123-ul*n:r.s123-ur*n;
    real normal=ml*ul+mr*ur+0.5*(l.s4+r.s4)-P0;
    real hl=G_OVER_GM1*l.s4/l.s0+0.5*dot(l.s123,l.s123);
    real hr=G_OVER_GM1*r.s4/r.s0+0.5*dot(r.s123,r.s123);
    real energy=ml*hl+mr*hr;
    return (State)(mass,normal*n+mass*ut,energy,mass*(mass>=0.?l.s56:r.s56),0.);
}
// Contact-resolving HLLC with an enthalpy-preserving normal-LLF fallback for strong rarefactions.
inline State hllc(State l,State r,real3 n,real wave){
    real ul=dot(l.s123,n), ur=dot(r.s123,n);
    real al=sqrt(G*l.s4/l.s0), ar=sqrt(G*r.s4/r.s0);
    real sl=fmin(ul-al,ur-ar),sr=fmax(ul+al,ur+ar);
    if(sl>=0)return flux(l,n);
    if(sr<=0)return flux(r,n);
    real L=l.s0*(sl-ul),R=r.s0*(sr-ur);
    real star=(r.s4-l.s4+L*ul-R*ur)/(L-R);
    real ps=l.s4+L*(star-ul);
    if(ps<=0 || star<=sl || star>=sr)
        return normal_llf(l,r,n,wave);
    State v=star>=0?l:r;
    real s=star>=0?sl:sr, u=star>=0?ul:ur;
    State U=cons(v),Us=U*((s-u)/(s-star));
    Us.s123+=Us.s0*(star-u)*n;
    Us.s4=((s-u)*U.s4-v.s4*u+ps*star)/(s-star);
    return flux(v,n)+s*(Us-U);
}
inline real mu(State v,real nu,real suth){
    if(suth<=0.0) return nu;
    real t=G*v.s4/v.s0;
    return nu*pow(t,1.5)*(1.+suth)/(t+suth);
}
// Use WLSQ for primitive reconstruction and distance-weighted Green-Gauss for viscous
// fluxes and turbulence (with cellLimited 0.9 on turbulence gradients, matching HiSA/OpenFOAM).
// Distance weighting alpha = gap_i / dn eliminates 10^4x gradient blow-ups on high-ratio prism-tet jumps.
kernel void gradients(global State *q,global int *ptr,global int *nb,global real4 *nm,
 global real4 *ds,global float4 *skew,global real *vol,global real *wall,global float4 *g,
 global State *freev,global real4 *eddy,real nu,real suth,int model,global float4 *away,int count){
    int i=get_global_id(0); if(i>=count) return;
    real3 nw=(real3)((real)away[i].x,(real)away[i].y,(real)away[i].z);
    State l=prim(q[i]);
    real3 u=0,v=0,w=0,t=0,k=0,o=0,dr=0,dp=0;
    real3 bu=0,bv=0,bw=0,bdr=0,bdp=0;
    real a00=0,a01=0,a02=0,a11=0,a12=0,a22=0,pshock=0;
    real kmin=l.s5, kmax=l.s5, omin=l.s6, omax=l.s6;
    real m=mu(l,nu,suth),d=wall[i],rho=l.s0;
    for(int f=ptr[i];f<ptr[i+1];++f){
        int j=nb[f]; real3 n=nm[f].xyz, a=n*nm[f].w/vol[i];
        State r=j>=0 ? prim(q[j]) : l;
        if(j>=0) pshock=fmax(pshock,fabs(r.s4-l.s4)/fmax(r.s4+l.s4,1e-30));
        if(j==-1 && dot(l.s123,n)<0) r=*freev;
        if(WALL(j) && model!=0){
            real dn=ds[f].w;
            r.s123=-l.s123; r.s5=-l.s5;
            if(model==3)r.s6=2.*60.*m/(rho*0.075*dn*dn)-l.s6;
        }else if(j==-4 || WALL(j)) r.s123-=2*dot(l.s123,n)*n;
        real alpha = (j>=0 && skew[f].w > 0.0f)
            ? clamp((real)skew[f].w / fmax(ds[f].w, 1e-30), 0.0, 1.0)
            : 0.5;
        State b=alpha*(r-l);
        real dt = alpha*(r.s4/r.s0 - l.s4/rho);
        u+=b.s1*a; v+=b.s2*a; w+=b.s3*a;
        t+=dt*a; k+=b.s5*a; o+=b.s6*a;
        dr+=b.s0*a; dp+=b.s4*a;
        if(j>=0){
            kmin=fmin(kmin,r.s5); kmax=fmax(kmax,r.s5);
            omin=fmin(omin,r.s6); omax=fmax(omax,r.s6);
        }else if(WALL(j) && model!=0){
            kmin=fmin(kmin,0.0); kmax=fmax(kmax,0.0);
            if(model==3){
                real w_wall=60.*m/(rho*0.075*ds[f].w*ds[f].w);
                omin=fmin(omin,w_wall); omax=fmax(omax,w_wall);
            }
        }
        real3 dv = j>=0 ? ds[f].xyz : 2.0*ds[f].xyz;
        // Thin layers on a curved wall: a neighbour round the bend sits lower in this cell's frame but at the same
        // distance from the wall. Its normal offset is therefore the difference in wall distance.
        if(j>=0) dv += (wall[j]-d-dot(dv,nw))*nw*dot(nw,nw);
        real wf = 1.0 / fmax(dot(dv, dv), 1e-30);
        real3 wv = wf * dv;
        a00 += wv.x*dv.x; a01 += wv.x*dv.y; a02 += wv.x*dv.z;
        a11 += wv.y*dv.y; a12 += wv.y*dv.z; a22 += wv.z*dv.z;
        State df = r - l;
        bu += df.s1*wv; bv += df.s2*wv; bw += df.s3*wv;
        bdr += df.s0*wv; bdp += df.s4*wv;
    }
    if(model>=2){
        // HiSA/OpenFOAM cellLimited Gauss linear 0.9 for turbulence gradients:
        // prevents sliver/high-ratio tets from amplifying |grad(nu_tilde)|^2 and cross-diffusion.
        real phi_k=1.0, phi_o=1.0;
        for(int f=ptr[i];f<ptr[i+1];++f){
            int j=nb[f];
            real3 rif = j>=0
                ? (0.5*ds[f].xyz + (real3)((real)skew[f].x,(real)skew[f].y,(real)skew[f].z))
                : ds[f].xyz;
            real dkf = dot(k, rif);
            if(dkf > 1e-30) phi_k = fmin(phi_k, 0.9*fmax(kmax - l.s5, 0.0) / dkf);
            else if(dkf < -1e-30) phi_k = fmin(phi_k, 0.9*fmin(kmin - l.s5, 0.0) / dkf);
            if(model==3){
                real dof = dot(o, rif);
                if(dof > 1e-30) phi_o = fmin(phi_o, 0.9*fmax(omax - l.s6, 0.0) / dof);
                else if(dof < -1e-30) phi_o = fmin(phi_o, 0.9*fmin(omin - l.s6, 0.0) / dof);
            }
        }
        k *= clamp(phi_k, 0.0, 1.0);
        o *= clamp(phi_o, 0.0, 1.0);
    }
    real3 lu,lv,lw,ldr,ldp;
    if(solve3x3(a00,a01,a02,a11,a12,a22,bu,&lu)){
        solve3x3(a00,a01,a02,a11,a12,a22,bv,&lv);
        solve3x3(a00,a01,a02,a11,a12,a22,bw,&lw);
        solve3x3(a00,a01,a02,a11,a12,a22,bdr,&ldr);
        solve3x3(a00,a01,a02,a11,a12,a22,bdp,&ldp);
        dr=ldr; dp=ldp;
    }else{
        lu=u; lv=v; lw=w;
    }
    // Store the third viscous velocity gradient in spare lanes. The
    // reconstruction reads xyz only, keeping storage at 128 bytes/cell.
    g[8*i]=(float4)(convert_float3(lu),(float)w.x);
    g[8*i+1]=(float4)(convert_float3(lv),(float)w.y);
    g[8*i+2]=(float4)(convert_float3(lw),(float)w.z);
    g[8*i+3]=(float4)(convert_float3(t),(float)pshock);
    g[8*i+4]=(float4)(convert_float3(u),0.0f);
    g[8*i+5]=(float4)(convert_float3(v),0.0f);
    g[8*i+6]=(float4)((float)dr.x,(float)dr.y,(float)dr.z,0.0f);
    g[8*i+7]=(float4)((float)dp.x,(float)dp.y,(float)dp.z,0.0f);
    real mt=0, src=0, src2=0, F1=0;
    real strain2=2*(sq(u.x)+sq(v.y)+sq(w.z))+sq(u.y+v.x)+sq(u.z+w.x)+sq(v.z+w.y);
    real3 rotv=(real3)(w.y-v.z,u.z-w.x,v.x-u.y);
    real rot=length(rotv);
    real rot2=dot(rotv,rotv);
    if(model==2){
        // NASA TMR SA-neg smooth S_tilde (Allmaras, Johnson & Spalart 2012, noft2) with cell-limited grad(nu_tilde).
        real a=fmax(l.s5,1e-6*freev->s5),chi=rho*a/m, fv1=1./(1.+pow(7.1/fmax(chi,1e-24),3.));
        real fv2=1.-chi/(1.+chi*fv1),ka2=0.41*0.41;
        real sbar=a*fv2/(ka2*d*d);
        real st=(sbar >= -0.7*rot)
            ? (rot + sbar)
            : (rot + rot*(0.49*rot + 0.9*sbar)/fmax((0.9 - 1.4)*rot - sbar, 1e-30));
        st=fmax(st,1e-20);
        real r=fmin(a/(st*ka2*d*d),10.);
        real gg=r+0.3*(pown(r,6)-r);
        real fw=gg*pow(65./(pown(gg,6)+64.),1./6.);
        real cw1=0.1355/ka2+1.622*1.5;
        mt=rho*a*fv1;
        src=rho*(0.1355*st*a+0.622*1.5*dot(k,k)-cw1*fw*sq(a/d));
        // Store exact destruction Jacobian rate (2*cw1*fw*a/d^2 >= 0) in F1 slot for implicit smoothing.
        F1=2.0*cw1*fw*a/(d*d);
    }
    if(model==3){
        // NASA TMR Menter SST-2003V: vorticity production + bounded cross-diffusion.
        real K=fmax(l.s5,1e-6*freev->s5), W=fmax(l.s6,1e-3*freev->s6);
        real cd_raw=2.*rho*0.856*dot(k,o)/W;
        real cd=fmax(cd_raw,1e-10);
        real a=sqrt(K)/(0.09*W*d), b=500.*m/(rho*d*d*W);
        F1=tanh(pown(fmin(fmax(a,b),4.*rho*0.856*K/(cd*d*d)),4));
        real F2=tanh(sq(fmax(2.*a,b)));
        real denom=fmax(0.31*W,sqrt(strain2)*F2);
        mt=rho*0.31*K/denom;
        real P=fmin(mt*rot2,10.*0.09*rho*K*W);
        real pw_rate=fmin(rot2,10.*0.09*W*denom/0.31);
        real gamma_sst=mix(0.4403546,0.5531667,F1);
        real beta_sst=mix(0.0828,0.075,F1);
        real cd_lim=clamp((1.-F1)*cd_raw,-10.*beta_sst*rho*W*W,10.*beta_sst*rho*W*W);
        src=P-0.09*rho*K*W;
        src2=gamma_sst*rho*pw_rate-beta_sst*rho*W*W+cd_lim;
    }
    eddy[i]=(real4)(mt,src,src2,F1);
}
// Smooth Venkatakrishnan slope limiters in FP32 using exact face-centroid offsets r_if = 0.5*dx + skew.
kernel void limiters(global State *q,global int *ptr,global int *nb,global real4 *ds,
 global float4 *skew,global real *vol,global float4 *grad,global float8 *lim,float venkat_k,float mach,int count){
    int i=get_global_id(0); if(i>=count) return;
    State l=prim(q[i]);
    float r0=(float)l.s0, u0=(float)l.s1, v0=(float)l.s2, w0=(float)l.s3, p0=(float)l.s4;
    float rmin=r0, rmax=r0, umin=u0, umax=u0, vmin=v0, vmax=v0, wmin=w0, wmax=w0, pmin=p0, pmax=p0;
    for(int f=ptr[i];f<ptr[i+1];++f){
        int j=nb[f];
        if(j>=0){
            State r=prim(q[j]);
            float rr=(float)r.s0, ru=(float)r.s1, rv=(float)r.s2, rw=(float)r.s3, rp=(float)r.s4;
            rmin=fmin(rmin,rr); rmax=fmax(rmax,rr);
            umin=fmin(umin,ru); umax=fmax(umax,ru);
            vmin=fmin(vmin,rv); vmax=fmax(vmax,rv);
            wmin=fmin(wmin,rw); wmax=fmax(wmax,rw);
            pmin=fmin(pmin,rp); pmax=fmax(pmax,rp);
        }
    }
    float3 gr=grad[8*i+6].xyz, gu=grad[8*i].xyz, gv=grad[8*i+1].xyz, gw=grad[8*i+2].xyz, gp=grad[8*i+7].xyz;
    // Limit only changes above venkat_k of the range the flow can show at this Mach number (Wang 2000, as SU2 does).
    // A bound tied to cell size keeps the limiter on in smooth flow and depends on the unit of length.
    float k2 = venkat_k*venkat_k, m2 = mach*mach;
    float eps_r = k2*2.0f*m2*m2, eps_u = k2*2.4f*m2, eps_p = k2*1.2f*m2*m2;
    float pr=1.0f, pu=1.0f, pv=1.0f, pw=1.0f, pp=1.0f;
    for(int f=ptr[i];f<ptr[i+1];++f){
        if(nb[f]>=0){
            float3 rf = 0.5f * (float3)((float)ds[f].x, (float)ds[f].y, (float)ds[f].z) + skew[f].xyz;
            float dr = dot(gr, rf), du = dot(gu, rf), dv = dot(gv, rf), dw = dot(gw, rf), dp = dot(gp, rf);
            pr = fmin(pr, venkat(dr>0.0f ? rmax-r0 : rmin-r0, dr, eps_r));
            pu = fmin(pu, venkat(du>0.0f ? umax-u0 : umin-u0, du, eps_u));
            pv = fmin(pv, venkat(dv>0.0f ? vmax-v0 : vmin-v0, dv, eps_u));
            pw = fmin(pw, venkat(dw>0.0f ? wmax-w0 : wmin-w0, dw, eps_u));
            pp = fmin(pp, venkat(dp>0.0f ? pmax-p0 : pmin-p0, dp, eps_p));
        }
    }
    // Share the tighter thermodynamic bound across the reconstruction.
    // Retain any stricter per-component velocity limits.
    float therm=fmin(pr,pp);
    lim[i] = (float8)(therm, fmin(pu,therm), fmin(pv,therm), fmin(pw,therm),
                      therm, 0.0f, 0.0f, 0.0f);
}
inline real3 g3(global float4 *g, int idx){
    float4 v = g[idx];
    return (real3)((real)v.x, (real)v.y, (real)v.z);
}
// Values on both sides of a face: half gradient, half centred difference (U-MUSCL, as SU2 and FUN3D), exact for linear
// fields on skewed faces. Falls back to the cell values only across strong shocks (pressure ratio above 2 to 4).
#define KAPPA 0.5
inline real shock(real a,real b){ return clamp((fabs(a-b)/fmax(a+b,1e-30)-0.35)/0.25,0.0,1.0); }
inline State slope(global float4 *g,global float8 *lim,int i,real3 to,real3 sk,State hop){
    State a=(State)(dot(g3(g,8*i+6),to),dot(g3(g,8*i),to),dot(g3(g,8*i+1),to),dot(g3(g,8*i+2),to),dot(g3(g,8*i+7),to),0.,0.,0.);
    State b=(State)(dot(g3(g,8*i+6),sk),dot(g3(g,8*i),sk),dot(g3(g,8*i+1),sk),dot(g3(g,8*i+2),sk),dot(g3(g,8*i+7),sk),0.,0.,0.);
    hop.s567=0.;
    float8 m=lim[i];
    return (State)(m.s0,m.s1,m.s2,m.s3,m.s4,0.,0.,0.)*((1.-KAPPA)*a+KAPPA*(hop+b));
}
inline State side(State v,State d,real theta){
    // A bound relative to the smaller neighbour cannot protect a cold donor. Limit its slope against its own state.
    return v+theta*fmin(1.,0.5/fmax(1.e-30,fmax(fabs(d.s0/v.s0),fabs(d.s4/v.s4))))*d;
}
inline real3 viscous_grad(global float4 *g,int i,int k){
    if(k==2)return (real3)(g[8*i].w,g[8*i+1].w,g[8*i+2].w);
    return g3(g,8*i+(k==3?3:4+k));
}
inline real3 corr(global float4 *g,int i,int j,int k,real3 dx,real3 n,real dn,real diff,
                    real wi,real wj){
    real3 v=viscous_grad(g,i,k);
    if(j>=0)v=wi*v+wj*viscous_grad(g,j,k);
    // OpenFOAM-style "limited 0.5" non-orthogonal face gradient guard: exact on orthogonal faces,
    // prevents skew slivers and high-AR prism corners from flipping viscous/thermal diffusion sign.
    real orth=diff/dn;
    real nonorth=dot(v, n - dx/dn);
    real lim_no=clamp(nonorth, -0.5*fabs(orth), 0.5*fabs(orth));
    return v + n*(orth - dot(v, n) + lim_no);
}
kernel void residual(global State *q,global int *ptr,global int *nb,global real4 *nm,
 global real4 *ds,global float4 *skew,global real *vol,global real *wall,global float4 *grad,
 global float8 *lim,global State *freev,global real4 *eddy,global State *rhs,global float *diag,
 global float2 *diag_t,global float *off,global float *off_t,global State *monitor,
 real nu,real suth,int model,real cfl,int order,int count){
    int i=get_global_id(0); if(i>=count) return;
    State l=prim(q[i]), sum=0,logv=0;
    real radius=0, radius_t=0, sum_ot=0, ml=mu(l,nu,suth);
    real4 el=eddy[i];
    float8 li = order>=2 ? lim[i] : (float8)(0.0f);
    for(int f=ptr[i];f<ptr[i+1];++f){
        int j=nb[f];real3 n=nm[f].xyz,dx=ds[f].xyz;
        real A=nm[f].w,dn=ds[f].w,un=dot(l.s123,n);
        State r=j>=0?prim(q[j]):l;
        if(j==-1)r=*freev;
        real wave=fmax(fabs(un)+sqrt(G*l.s4/l.s0),fabs(dot(r.s123,n))+sqrt(G*r.s4/r.s0));
        State F=0;
        real pw=l.s4;
        if(WALL(j)||j==-4){
            // 1D acoustic half-Riemann wall impedance: damps startup shock impact without supersonic |un|
            // overshoot, and reduces identically to static wall pressure pw = l.s4 as un -> 0 on no-slip walls.
            real a=sqrt(G*l.s4/l.s0), pf=l.s4;
            if(order>=2 && (model==0 || j==-4)){
                // pressure and normal speed on the wall itself; the cell centre alone is first order on curved walls
                pf+=(real)li.s4*dot(g3(grad,8*i+7),dx);
                pf=clamp(pf,0.5*l.s4,2.0*l.s4);
                un+=(real)li.s1*dot(g3(grad,8*i),dx)*n.x+(real)li.s2*dot(g3(grad,8*i+1),dx)*n.y+(real)li.s3*dot(g3(grad,8*i+2),dx)*n.z;
            }
            pw=fmax(0.01*l.s4,pf+l.s0*un*a);
            F.s123=(pw-P0)*n;
            if(WALL(j) && model!=0){
                r.s123=0; r.s5=0;
                if(model==3)r.s6=60.*ml/(l.s0*0.075*dn*dn);
            }
        }else{
            State lf = l, rf = r;
            real strong = shock(l.s4,r.s4);
            if(order>=2 && j>=0){
                real3 sk = (real3)((real)skew[f].x, (real)skew[f].y, (real)skew[f].z);
                real3 rif = 0.5 * dx + sk;
                real3 rjf = -0.5 * dx + sk;
                // Purely geometric skew & volume-jump guard (constant in time -> zero switching chatter):
                // keeps 100% 2nd-order MUSCL on smooth prism/tet faces while preventing wild extrapolation
                // across pathological >12:1 prism-tet volume jumps and sharp 90-deg miter corners.
                real skew_ratio = length(sk) / fmax(length(dx), 1e-30);
#ifdef EXACT
                // adaptive meshes: one large cell against its halves has skew 0.5 and volume ratio 8 by design
                real f_skew = clamp((0.75 - skew_ratio) / 0.15, 0.0, 1.0);
                real f_vol = clamp((24.0 - fmax(vol[i], vol[j]) / fmax(fmin(vol[i], vol[j]), 1e-30)) / 8.0, 0.0, 1.0);
#else
                real f_skew = clamp((0.35 - skew_ratio) / 0.15, 0.0, 1.0);
                real vr = fmax(vol[i], vol[j]) / fmax(fmin(vol[i], vol[j]), 1e-30);
                real f_vol = clamp((12.0 - vr) / 8.0, 0.0, 1.0);
#endif
                real f_geom = fmin(f_skew, f_vol);
                real theta = f_geom * (1.-strong);
                State hop = 0.5*(r-l);
                lf=side(l,slope(grad,lim,i,rif,sk,hop),theta);
                rf=side(r,slope(grad,lim,j,rjf,sk,-hop),theta);
            }
            // Pure 2nd-order HLLC in smooth flow & boundary layers; blend enthalpy-preserving normal_llf across shocks.
            F=hllc(lf,rf,n,wave);
            if(strong>0.) F=mix(F,normal_llf(l,r,n,wave),strong);
            if(j==-1){
                if(un>=sqrt(G*l.s4/l.s0)) F=flux(l,n);
                else if(dot(r.s123,n)<=-sqrt(G*r.s4/r.s0)) F=flux(r,n);
                logv.s4+=A*F.s0; logv.s5+=A*fabs(F.s0);
            }
        }
        real diff=0, dt_f=0, ot_f=0; real3 shear=0;
        if(model!=0 && (j>=0||WALL(j))){
            // Conservative distance-weighted face interpolation (wi = 1 - gap_i/dn, wj = gap_i/dn;
            // exact 0.5 on uniform meshes and bit-exact symmetric across any hybrid prism-tet jump).
            real alpha = (j>=0 && skew[f].w > 0.0f)
                ? clamp((real)skew[f].w / fmax(dn, 1e-30), 0.0, 1.0)
                : 0.5;
            real wi = 1.0 - alpha, wj = alpha;
            real m=j>=0?(wi*ml+wj*mu(r,nu,suth)):ml;
            real4 e=j>=0?(wi*el+wj*eddy[j]):(real4)(0.);
            real mt=e.x;
            real3 u=corr(grad,i,j,0,dx,n,dn,r.s1-l.s1,wi,wj);
            real3 v=corr(grad,i,j,1,dx,n,dn,r.s2-l.s2,wi,wj);
            real3 w=corr(grad,i,j,2,dx,n,dn,r.s3-l.s3,wi,wj);
            shear=(m+mt)*((real3)(dot(u,n),dot(v,n),dot(w,n))+n.x*u+n.y*v+n.z*w
                  -2./3.*(u.x+v.y+w.z)*n);
            if(j>=0){
                real3 t=corr(grad,i,j,3,dx,n,dn,r.s4/r.s0-l.s4/l.s0,wi,wj);
                real3 uf=wi*l.s123+wj*r.s123;
                F.s4-=dot(shear,uf)+G_OVER_GM1*(m/PR+mt/PRT)*dot(t,n);
            }
            F.s123-=shear;
            real dk=model==2?1.5*(m+(wi*l.s0*l.s5+wj*r.s0*r.s5)):m+mt*mix(1.,0.85,e.w);
            real dw=model==3?(m+mt*mix(0.856,0.5,e.w)):0.0;
            if(model>=2)F.s5-=dk*(r.s5-l.s5)/dn;
            if(model==3)F.s6-=dw*(r.s6-l.s6)/dn;
            diff=fmax(2*(m+mt),fmax(dk,dw))/(fmin(l.s0,r.s0)*dn);
            if(model>=2){
                real td=fmax(dk,dw);
                dt_f=A*(fmax(F.s0,0.)/l.s0+td/(l.s0*dn));
                if(j>=0) ot_f=A*(fmax(-F.s0,0.)/r.s0+td/(r.s0*dn));
            }
        }else if(model>=2 && j==-1){
            dt_f=A*fmax(F.s0,0.)/l.s0;
        }
        if(j==-3){
            logv.s012+=A*((pw-P0)*n-shear);
            logv.s3-=A*shear.x;
            logv.s6=fmax(logv.s6,dn*sqrt(l.s0*length(shear-dot(shear,n)*n))/ml);
        }
        sum+=A*F;
        real coeff=A*(0.525*wave+diff);
        off[f]=j>=0?(float)coeff:0.0f;
        off_t[f]=j>=0?(float)ot_f:0.0f;
        radius+=coeff;
        radius_t+=dt_f;
        sum_ot+=ot_f;
    }
    sum.s56-=el.yz*vol[i];
    real dbase=radius*(1.+1./cfl);
    diag[i]=(float)dbase;
    // Unconditionally diagonally-dominant scalar upwind+diffusive turbulence diagonal (zero acoustic wave).
    real cfl_t=fmin(cfl,12.0);
    real dbase_t=fmax(radius_t,sum_ot)+radius/cfl_t;
    real dt5=dbase_t, dt6=dbase_t;
    if(model==2){
        dt5+=el.w*vol[i]+fmax(0.,-el.y)*vol[i]/fmax(q[i].s5,1e-30);
    }else if(model==3){
        real W=fmax(l.s6,1e-3*freev->s6);
        real beta_sst=mix(0.0828,0.075,el.w);
        dt5+=0.09*W*vol[i];
        dt6+=2.0*beta_sst*W*vol[i]+fmax(0.,-el.z)*vol[i]/fmax(q[i].s6,1e-30);
    }
    diag_t[i]=(float2)((float)dt5,(float)dt6);
    rhs[i]=-sum;
    // per wave rate of the cell: rounding in huge far cells must not hide whether the flow at the body has settled
    logv.s7=(dot(sum.s0123,sum.s0123)+sq(sum.s4))/sq(radius);
    monitor[i]=logv;
}

// FP32 two-level aggregation V-cycle preconditioner (flow) + exact upwind/diffusive smoother (turbulence).
inline StateF to_f(State s){
    return (StateF)((float)s.s0,(float)s.s1,(float)s.s2,(float)s.s3,(float)s.s4,(float)s.s5,(float)s.s6,0.0f);
}
inline StateF defect(int i,global int *ptr,global int *nb,global float *off,
                     global float *diag,global State *b,global StateF *x){
    StateF r=to_f(b[i])-diag[i]*x[i];
    for(int f=ptr[i];f<ptr[i+1];f++) if(nb[f]>=0)r+=off[f]*x[nb[f]];
    return r;
}
kernel void smooth(global int *ptr,global int *nb,global float *off,global float *off_t,
 global float *diag,global float2 *diag_t,global State *b,global StateF *x,global StateF *y,int count){
    int i=get_global_id(0); if(i>=count) return;
    float d0=diag[i];
    float2 dt=diag_t[i];
    StateF r=to_f(b[i]);
    r.s0123-=d0*x[i].s0123;
    r.s4-=d0*x[i].s4;
    r.s5-=dt.x*x[i].s5;
    r.s6-=dt.y*x[i].s6;
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f];
        if(j>=0){
            float of=off[f], ot=off_t[f];
            StateF xj=x[j];
            r.s0123+=of*xj.s0123;
            r.s4+=of*xj.s4;
            r.s5+=ot*xj.s5;
            r.s6+=ot*xj.s6;
        }
    }
    StateF out=x[i];
    out.s0123+=0.8f*r.s0123/d0;
    out.s4+=0.8f*r.s4/d0;
    out.s5+=0.8f*r.s5/fmax(dt.x,1e-30f);
    out.s6+=0.8f*r.s6/fmax(dt.y,1e-30f);
    y[i]=out;
}
// Inserted wedges are numbered by layer. Their first two faces are the
// triangular ends. Require reciprocal caps and increasing IDs so every
// chain has one writer. Side faces and unmatched ends remain explicit.
kernel void prism_links(global int *ptr, global int *nb, global uchar *corners,
                        global int2 *links, int count){
    int i=get_global_id(0); if(i>=count) return;
    int lo=-1,hi=-1;
    if(corners[i]==6){
        int a=nb[ptr[i]], b=nb[ptr[i]+1];
        if(a>=0 && a<i && corners[a]==6 && nb[ptr[a]+1]==i) lo=a;
        if(b>i && corners[b]==6 && nb[ptr[b]]==i) hi=b;
    }
    links[i]=(int2)(lo,hi);
}
inline StateF components(float4 v){
    return (StateF)(v.x,v.x,v.x,v.x,v.x,v.y,v.z,1.f);
}
// One Thomas factorization for the five mean-flow components, two for
// the turbulence equations. Neighbours outside the line use the prior sweep.
kernel void line_smooth(global int *ptr,global int *nb,global float *off,global float *off_t,
 global float *diag,global float2 *diag_t,global State *rhs,global int2 *links,
 global float4 *factor,global StateF *x,global StateF *y,int count){
    int i=get_global_id(0); if(i>=count || links[i].x>=0) return;
    for(;;){
        int2 link=links[i];
        float4 pivot=(float4)(diag[i],diag_t[i],1.f), upper=0.f;
        StateF r=to_f(rhs[i]);
        for(int f=ptr[i];f<ptr[i+1];f++){
            int j=nb[f]; if(j<0) continue;
            float4 a=(float4)(off[f],off_t[f],off_t[f],0.f);
            if(j==link.x){
                pivot-=a*factor[j];
                r+=components(a)*y[j];
            }else if(j==link.y){
                upper=a;
            }else{
                r+=components(a)*x[j];
            }
        }
        factor[i]=upper/pivot;
        y[i]=r/components(pivot);
        if(link.y<0) break;
        i=link.y;
    }
    StateF next=0.f;
    while(i>=0){
        next=y[i]+components(factor[i])*next;
        y[i]=0.2f*x[i]+0.8f*next;
        i=links[i].x;
    }
}
// Exact analytical 3D Euler flux Jacobian product A_f * J_c(q_j, n_f) * dx_j (matrix-free, zero extra VRAM).
inline StateF euler_jac_f(State qj, StateF dx, real4 nm_f){
    float rho = (float)qj.s0;
    float inv_r = 1.0f / fmax(rho, 1e-12f);
    float ux = (float)qj.s1 * inv_r;
    float uy = (float)qj.s2 * inv_r;
    float uz = (float)qj.s3 * inv_r;
    float q2 = ux*ux + uy*uy + uz*uz;
    float gm1 = (float)GM1;
    float p = gm1 * ((float)qj.s4 - 0.5f * rho * q2);
    float H = ((float)qj.s4 + p) * inv_r;
    float nx = (float)nm_f.x, ny = (float)nm_f.y, nz = (float)nm_f.z, A = (float)nm_f.w;
    float un = ux*nx + uy*ny + uz*nz;
    float dp = gm1 * (0.5f * q2 * dx.s0 - (ux*dx.s1 + uy*dx.s2 + uz*dx.s3) + dx.s4);
    float df0 = dx.s1*nx + dx.s2*ny + dx.s3*nz;
    float df1 = ux*df0 + (dx.s1 - ux*dx.s0)*un + dp*nx;
    float df2 = uy*df0 + (dx.s2 - uy*dx.s0)*un + dp*ny;
    float df3 = uz*df0 + (dx.s3 - uz*dx.s0)*un + dp*nz;
    float df4 = H*df0 + (dx.s4 + dp - H*dx.s0)*un;
    return A * (StateF)(df0, df1, df2, df3, df4, 0.0f, 0.0f, 0.0f);
}
// Matrix-free 3D DPLUR / LU-SGS point smoother (Wright-Candler-Bose) for tet meshes without prism stacks.
kernel void lusgs_smooth(global State *q,global int *ptr,global int *nb,global real4 *nm,
 global float *off,global float *off_t,global float *diag,global float2 *diag_t,global State *rhs,
 global StateF *x,global StateF *y,int count){
    int i=get_global_id(0); if(i>=count) return;
    float d0=diag[i];
    float2 dt=diag_t[i];
    StateF r=to_f(rhs[i]);
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f];
        if(j>=0){
            StateF xj=x[j];
            float of=off[f], ot=off_t[f];
            StateF jf=euler_jac_f(q[j], xj, nm[f]);
            r.s0123 += of*xj.s0123 - 0.5f*jf.s0123;
            r.s4    += of*xj.s4    - 0.5f*jf.s4;
            r.s5    += ot*xj.s5;
            r.s6    += ot*xj.s6;
        }
    }
    StateF next=(StateF)(r.s0/d0, r.s1/d0, r.s2/d0, r.s3/d0, r.s4/d0,
                         r.s5/fmax(dt.x,1e-30f), r.s6/fmax(dt.y,1e-30f), 0.0f);
    y[i]=0.2f*x[i]+0.8f*next;
}
inline void line_jac(State qj, float4 nm, float off, float M[25]){
    // block that multiplies the neighbour's update: 0.5*J(qj) - off*I
    for(int c=0;c<5;c++){
        StateF e=(StateF)(c==0,c==1,c==2,c==3,c==4,0.f,0.f,0.f);
        StateF v=0.5f*euler_jac_f(qj,e,(real4)((real)nm.x,(real)nm.y,(real)nm.z,(real)nm.w))-off*e;
        M[c]=v.s0; M[5+c]=v.s1; M[10+c]=v.s2; M[15+c]=v.s3; M[20+c]=v.s4;
    }
}
// Inverse pivots of the block tridiagonal system along every stack (once per step). The five flow equations must stay
// coupled: solving only the scalar dissipation along the stack and lagging the acoustic part diverges, and stalled GMRES.
kernel void line_factor(global State *q,global int *ptr,global int *nb,global real4 *nm,global float *off,
 global float *diag,global int2 *links,global float *inv,int count){
    int i=get_global_id(0); if(i>=count || links[i].x>=0) return;
    float P[25],L[25],U[25],T[25],M[25];
    for(;;){
        for(int k=0;k<25;k++) M[k]=k%6==0?diag[i]:0.f;
        int lo=links[i].x;
        if(lo>=0){
            int f=ptr[i]; while(nb[f]!=lo) f++;
            float4 n=(float4)((float)nm[f].x,(float)nm[f].y,(float)nm[f].z,(float)nm[f].w);
            line_jac(q[lo],n,off[f],L); n.xyz=-n.xyz; line_jac(q[i],n,off[f],U);
            for(int r=0;r<5;r++) for(int c=0;c<5;c++){ float v=0.f; for(int k=0;k<5;k++) v+=P[5*r+k]*U[5*k+c]; T[5*r+c]=v; }
            for(int r=0;r<5;r++) for(int c=0;c<5;c++){ float v=0.f; for(int k=0;k<5;k++) v+=L[5*r+k]*T[5*k+c]; M[5*r+c]-=v; }
        }
        for(int k=0;k<25;k++) P[k]=k%6==0?1.f:0.f;
        for(int c=0;c<5;c++){
            float d=1.f/M[6*c];
            for(int k=0;k<5;k++){ M[5*c+k]*=d; P[5*c+k]*=d; }
            for(int r=0;r<5;r++) if(r!=c){ float m=M[5*r+c]; for(int k=0;k<5;k++){ M[5*r+k]-=m*M[5*c+k]; P[5*r+k]-=m*P[5*c+k]; } }
        }
        for(int k=0;k<25;k++) inv[25*i+k]=P[k];
        if(links[i].y<0) break;
        i=links[i].y;
    }
}
inline StateF line_mul(global float *P,StateF v){
    StateF r=0.f;
    r.s0=P[0]*v.s0+P[1]*v.s1+P[2]*v.s2+P[3]*v.s3+P[4]*v.s4;
    r.s1=P[5]*v.s0+P[6]*v.s1+P[7]*v.s2+P[8]*v.s3+P[9]*v.s4;
    r.s2=P[10]*v.s0+P[11]*v.s1+P[12]*v.s2+P[13]*v.s3+P[14]*v.s4;
    r.s3=P[15]*v.s0+P[16]*v.s1+P[17]*v.s2+P[18]*v.s3+P[19]*v.s4;
    r.s4=P[20]*v.s0+P[21]*v.s1+P[22]*v.s2+P[23]*v.s3+P[24]*v.s4;
    return r;
}
// Line smoother: exact along the stacks (5 coupled flow equations, scalar turbulence), previous sweep elsewhere.
kernel void lusgs_line_smooth(global State *q,global int *ptr,global int *nb,global real4 *nm,
 global float *off,global float *off_t,global float *diag,global float2 *diag_t,global State *rhs,
 global int2 *links,global float4 *factor,global float *inv,global StateF *x,global StateF *y,int count){
    int i=get_global_id(0); if(i>=count || links[i].x>=0) return;
    for(;;){
        int2 link=links[i];
        float2 pivot=diag_t[i], upper=0.f;
        StateF r=to_f(rhs[i]);
        for(int f=ptr[i];f<ptr[i+1];f++){
            int j=nb[f]; if(j<0) continue;
            if(j==link.y){ upper=(float2)(off_t[f],off_t[f]); continue; }
            StateF v=j==link.x?y[j]:x[j];
            if(j==link.x) pivot-=off_t[f]*factor[j].xy;
            StateF h=off[f]*v-0.5f*euler_jac_f(q[j],v,nm[f]);
            h.s56=off_t[f]*v.s56; h.s7=0.f;
            r+=h;
        }
        pivot=fmax(pivot,1e-30f);
        factor[i].xy=upper/pivot;
        StateF z=line_mul(inv+25*i,r); z.s56=r.s56/pivot;
        y[i]=z;
        if(link.y<0) break;
        i=link.y;
    }
    StateF next=0.f; int up=-1;
    while(i>=0){
        StateF z=y[i];
        if(up>=0){
            int f=ptr[i]; while(nb[f]!=up) f++;
            StateF h=line_mul(inv+25*i,off[f]*next-0.5f*euler_jac_f(q[up],next,nm[f]));
            h.s56=factor[i].xy*next.s56; h.s7=0.f;
            z+=h;
        }
        next=z;
        y[i]=0.2f*x[i]+0.8f*z;
        up=i; i=links[i].x;
    }
}
// Matrix-free 5-equation flow operator A * v matching lusgs_line_smooth (HiSA GMRES linear operator).
kernel void flow_matvec(global State *q,global int *ptr,global int *nb,global real4 *nm,
 global float *off,global float *diag,global StateF *v_in,global State *w_out,int count){
    int i=get_global_id(0); if(i>=count) return;
    StateF vi=v_in[i];
    StateF res=diag[i]*vi;
    for(int f=ptr[i];f<ptr[i+1];f++){
        int j=nb[f];
        if(j>=0){
            StateF vj=v_in[j];
            StateF jf=euler_jac_f(q[j], vj, nm[f]);
            res.s0123 -= off[f]*vj.s0123 - 0.5f*jf.s0123;
            res.s4    -= off[f]*vj.s4    - 0.5f*jf.s4;
        }
    }
    w_out[i]=(State)((real)res.s0,(real)res.s1,(real)res.s2,(real)res.s3,(real)res.s4,0.,0.,0.);
}
#ifdef SPLIT
typedef float2 sum_t;
inline float2 add2(float2 a,float2 b){ float s=a.x+b.x,t=s-a.x,e=(a.x-(s-t))+(b.x-t)+a.y+b.y,h=s+e; return (float2)(h,e-(h-s)); }
inline float2 mul2(float a,float b){ float p=a*b; return (float2)(p,fma(a,b,-p)); }
inline float2 dot5(StateF x,StateF y){
    return add2(add2(add2(add2(mul2(x.s0,y.s0),mul2(x.s1,y.s1)),mul2(x.s2,y.s2)),mul2(x.s3,y.s3)),mul2(x.s4,y.s4));
}
#else
typedef double sum_t;
inline double add2(double a,double b){ return a+b; }
inline double dot5(StateF x,StateF y){
    return (double)x.s0*(double)y.s0 + (double)x.s1*(double)y.s1
         + (double)x.s2*(double)y.s2 + (double)x.s3*(double)y.s3
         + (double)x.s4*(double)y.s4;
}
#endif
// Deterministic workgroup parallel dot product over the 5 mean-flow components (FP64 or paired FP32 partial sums).
kernel void flow_dot(global StateF *a,global StateF *b,global sum_t *partials,int count){
    local sum_t sdata[128];
    int gid=get_global_id(0);
    int lid=get_local_id(0);
    int lsz=get_local_size(0);
    sum_t acc=0;
    if(gid<count) acc=dot5(a[gid],b[gid]);
    sdata[lid]=acc;
    barrier(CLK_LOCAL_MEM_FENCE);
    for(int s=lsz>>1; s>0; s>>=1){
        if(lid<s) sdata[lid]=add2(sdata[lid],sdata[lid+s]);
        barrier(CLK_LOCAL_MEM_FENCE);
    }
    if(lid==0) partials[get_group_id(0)]=sdata[0];
}
kernel void flow_scale(global StateF *src,global StateF *dst,float alpha,int count){
    int i=get_global_id(0); if(i>=count) return;
    StateF v=src[i];
    dst[i]=(StateF)(alpha*v.s0,alpha*v.s1,alpha*v.s2,alpha*v.s3,alpha*v.s4,0.f,0.f,0.f);
}
kernel void flow_axpy(global StateF *y,global StateF *x,float alpha,int count){
    int i=get_global_id(0); if(i>=count) return;
    StateF yi=y[i], xi=x[i];
    yi.s0123 += alpha*xi.s0123;
    yi.s4    += alpha*xi.s4;
    y[i]=yi;
}
kernel void flow_copy_turb(global StateF *dst,global StateF *turb_src,int count){
    int i=get_global_id(0); if(i>=count) return;
    StateF d=dst[i], t=turb_src[i];
    d.s56=t.s56;
    dst[i]=d;
}
kernel void coarse(global int *ptr,global int *nb,global float *off,global float *diag,
 global State *b,global StateF *x,global int *members,global int *group,
 global StateF *cx,global StateF *cy,int count,int ncoarse){
    int k=get_global_id(0); if(k>=ncoarse) return;
    StateF r=0.0f; float D=0.0f;
    for(int p=8*k;p<min(8*k+8,count);p++){
        int i=members[p];
        r+=defect(i,ptr,nb,off,diag,b,x);
        D+=diag[i];
        for(int f=ptr[i];f<ptr[i+1];f++){
            int j=nb[f];
            if(j>=0){
                int h=group[j];
                if(h==k) D-=off[f]; else r+=off[f]*cx[h];
            }
        }
    }
    cy[k]=0.2f*cx[k]+0.8f*r/fmax(D,1e-30f);
}
kernel void prolong(global StateF *x,global int *group,global StateF *cx,int count){
    int i=get_global_id(0); if(i>=count) return;
    StateF c=cx[group[i]];
    // Prolongate flow equations only; stiff near-wall turbulence stays on fine-grid implicit smoother.
    x[i].s0123+=c.s0123;
    x[i].s4+=c.s4;
}
#ifdef SPLIT
typedef float wide; typedef float8 wide8;
#define convert_wide8 convert_float8
typedef float16 Kept;
inline float8 value(Kept k){ return k.lo; }
// value + rest + d, exact but for the last bits of the rest: those are cut so that the pair fits one FP64 number
// and a restart goes on bit for bit.
inline Kept plus(Kept k,float8 d){
    float8 s=k.lo+d,t=s-k.lo,e=(k.lo-(s-t))+(d-t)+k.hi,c=fabs(s)*2.7939677e-9f;
    e=(e+c)-c;
    float8 h=s+e;
    return (Kept)(h,e-(h-s));
}
inline Kept with5(Kept k,float v){ if(v>k.s5){ k.s5=v; k.sd=0; } return k; }
inline Kept with6(Kept k,float v){ if(v>k.s6){ k.s6=v; k.se=0; } return k; }
#else
typedef double wide; typedef double8 wide8; typedef double8 Kept;
#define convert_wide8 convert_double8
inline double8 value(Kept k){ return k; }
inline Kept plus(Kept k,double8 d){ return k+d; }
inline Kept with5(Kept k,double v){ k.s5=fmax(k.s5,v); return k; }
inline Kept with6(Kept k,double v){ k.s6=fmax(k.s6,v); return k; }
#endif
inline wide pressure(wide8 q){ return (wide)GM1*(q.s4-0.5*dot(q.s123,q.s123)/q.s0); }
#ifdef MIXED
kernel void pack(global Kept *q,global StateF *qf,int count){ int i=get_global_id(0); if(i<count) qf[i]=convert_float8(value(q[i])); }
#endif
kernel void advance(global Kept *q,global StateF *dx,global State *freev,int model,int order,global int *flag,int count){
    int i=get_global_id(0); if(i>=count) return;
    Kept kept=q[i];
    wide8 old=value(kept),d=convert_wide8(dx[i]); d.s7=0;
    wide p_old=pressure(old), tiny=1e-7;
    // Smooth relative change guard: bounds startup shocks at 25%/step while preserving full Newton step at steady state.
    wide dr_rel=fabs(d.s0)/fmax(old.s0,tiny);
    wide8 cand=old+d;
    wide dp_rel=cand.s0>1e-7 ? fabs(pressure(cand)-p_old)/fmax(p_old,tiny) : 1.0;
    wide max_rel=fmax(dr_rel,dp_rel);
    wide w=max_rel>0.25 ? 0.25/max_rel : 1.0;
    // Defect-correction damping (1st-order LHS preconditioning 2nd-order MUSCL RHS has spectral radius <= 2.0;
    // factor 0.70 keeps |1 - 0.70*lambda| <= 0.40 for all wavenumbers at arbitrarily high CFL).
    wide w_dc = (order >= 2) ? 0.70 * w : w;
    d.s0123 *= w_dc;
    d.s4 *= w_dc;
    if(model>=2){
        d.s56 *= w;
        d.s56=clamp(d.s56,-0.5*old.s56,1.0*old.s56);
    }else{
        d.s56=0.0;
    }
    wide a=1.;
    for(int k=0;k<16;k++,a*=0.5){
        Kept next=plus(kept,a*d);
        wide8 v=value(next);
        if(all(isfinite(v)) && v.s0>1e-7 && pressure(v)>1e-7){
            if(model>=2)next=with5(next,fmax(old.s5*0.05,(wide)freev->s5*1e-6*v.s0));
            if(model==3)next=with6(next,fmax(old.s6*0.05,(wide)freev->s6*1e-3*v.s0));
            q[i]=next;
            if(k) atomic_inc(flag+1);
            return;
        }
    }
    atomic_or(flag,1);
}
"""
