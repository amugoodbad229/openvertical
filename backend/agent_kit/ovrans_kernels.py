"""OpenCL C kernels for the OpenVertical 3D GPU finite-volume RANS backend.

State, fluxes and residual sums use FP64. Gradients, face skew offsets, slope
limiters and multigrid corrections use FP32. Accuracy must be checked for
each case. MUSCL reconstruction applies to density, velocity and pressure.
"""

SOURCE = r"""
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#define G 1.4
#define P0 (1./G)
#define WALL(j) ((j)==-2 || (j)==-3)
typedef double8 State;
typedef float8 StateF;
inline double sq(double a){return a*a;}
inline float venkat(float dmax, float dv, float eps2){
    if(fabs(dv) <= 1e-12f) return 1.0f;
    float dm = dmax;
    float num = dm*dm + eps2 + 2.0f*dm*dv;
    float den = dm*dm + 2.0f*dv*dv + dm*dv + eps2;
    return clamp(num / fmax(den, 1e-30f), 0.0f, 1.0f);
}
// Solve 3x3 symmetric linear system A * g = b (inverse-distance weighted least squares).
inline int solve3x3(double a00,double a01,double a02,double a11,double a12,double a22,
                    double3 b, double3 *out){
    double c00 = a11*a22 - a12*a12;
    double c01 = a02*a12 - a01*a22;
    double c02 = a01*a12 - a02*a11;
    double c11 = a00*a22 - a02*a02;
    double c12 = a01*a02 - a00*a12;
    double c22 = a00*a11 - a01*a01;
    double det = a00*c00 + a01*c01 + a02*c02;
    double tr = a00 + a11 + a22;
    if(fabs(det) <= 1e-14 * tr * tr * tr) return 0;
    double inv = 1.0 / det;
    *out = (double3)(
        inv * (c00*b.x + c01*b.y + c02*b.z),
        inv * (c01*b.x + c11*b.y + c12*b.z),
        inv * (c02*b.x + c12*b.y + c22*b.z)
    );
    return 1;
}
inline State prim(State q){
    double3 u=q.s123/q.s0;
    return (State)(q.s0,u,0.4*(q.s4-0.5*dot(q.s123,u)),q.s56/q.s0,0.);
}
inline State cons(State v){
    return (State)(v.s0,v.s0*v.s123,2.5*v.s4+0.5*v.s0*dot(v.s123,v.s123),v.s0*v.s56,0.);
}
inline State flux(State v,double3 n){
    double un=dot(v.s123,n);
    State f=un*cons(v);
    f.s123+=v.s4*n; f.s4+=v.s4*un;
    return f;
}
// Shock stabilization for the normal Euler subsystem. A full-state LLF
// flux transfers tangential momentum and omega at the acoustic speed even
// when no mass crosses the face. Convect them with the signed mass flux,
// including the kinetic energy of the same upwind tangential velocity.
inline State normal_llf(State l,State r,double3 n,double wave){
    double ul=dot(l.s123,n),ur=dot(r.s123,n);
    double ml=0.5*l.s0*(ul+wave),mr=0.5*r.s0*(ur-wave);
    double mass=ml+mr;
    double3 ut=mass>=0.?l.s123-ul*n:r.s123-ur*n;
    double normal=ml*ul+mr*ur+0.5*(l.s4+r.s4);
    double energy=ml*(2.5*l.s4/l.s0+0.5*ul*ul)
                 +mr*(2.5*r.s4/r.s0+0.5*ur*ur)
                 +0.5*(l.s4*ul+r.s4*ur+mass*dot(ut,ut));
    return (State)(mass,normal*n+mass*ut,energy,mass*(mass>=0.?l.s56:r.s56),0.);
}
// Contact-resolving HLLC with a local Lax-Friedrichs fallback for strong rarefactions.
inline State hllc(State l,State r,double3 n,double wave){
    double ul=dot(l.s123,n), ur=dot(r.s123,n);
    double al=sqrt(G*l.s4/l.s0), ar=sqrt(G*r.s4/r.s0);
    double sl=fmin(ul-al,ur-ar),sr=fmax(ul+al,ur+ar);
    if(sl>=0)return flux(l,n);
    if(sr<=0)return flux(r,n);
    double L=l.s0*(sl-ul),R=r.s0*(sr-ur);
    double star=(r.s4-l.s4+L*ul-R*ur)/(L-R);
    double ps=l.s4+L*(star-ul);
    if(ps<=0 || star<=sl || star>=sr)
        return 0.5*(flux(l,n)+flux(r,n)-wave*(cons(r)-cons(l)));
    State v=star>=0?l:r;
    double s=star>=0?sl:sr, u=star>=0?ul:ur;
    State U=cons(v),Us=U*((s-u)/(s-star));
    Us.s123+=Us.s0*(star-u)*n;
    Us.s4=((s-u)*U.s4-v.s4*u+ps*star)/(s-star);
    return flux(v,n)+s*(Us-U);
}
inline double mu(State v,double nu,double suth){
    double t=G*v.s4/v.s0;
    return nu*pow(t,1.5)*(1.+suth)/(t+suth);
}
// Use WLSQ for primitive reconstruction and Green-Gauss for viscous
// fluxes and turbulence. On skew, thin prisms, a least-squares velocity
// slope can be amplified by the non-orthogonal viscous correction.
kernel void gradients(global State *q,global int *ptr,global int *nb,global double4 *nm,
 global double4 *ds,global double *vol,global double *wall,global float4 *g,global State *freev,
 global double4 *eddy,double nu,double suth,int model){
    int i=get_global_id(0); State l=prim(q[i]);
    double3 u=0,v=0,w=0,t=0,k=0,o=0,dr=0,dp=0;
    double3 bu=0,bv=0,bw=0,bdr=0,bdp=0;
    double a00=0,a01=0,a02=0,a11=0,a12=0,a22=0;
    double m=mu(l,nu,suth),d=wall[i],rho=l.s0;
    for(int f=ptr[i];f<ptr[i+1];++f){
        int j=nb[f]; double3 n=nm[f].xyz, a=n*nm[f].w/vol[i];
        State r=j>=0 ? prim(q[j]) : l;
        if(j==-1 && dot(l.s123,n)<0) r=*freev;
        if(WALL(j) && model!=0){
            r.s123=-l.s123; r.s5=-l.s5;
            if(model==3)r.s6=2.*60.*m/(rho*0.075*d*d)-l.s6;
        }else if(j==-4 || WALL(j)) r.s123-=2*dot(l.s123,n)*n;
        State b=0.5*(r-l);
        double dt = r.s4/r.s0 - l.s4/rho;
        u+=b.s1*a; v+=b.s2*a; w+=b.s3*a;
        t+=0.5*dt*a; k+=b.s5*a; o+=b.s6*a;
        dr+=b.s0*a; dp+=b.s4*a;
        double3 dv = j>=0 ? ds[f].xyz : 2.0*ds[f].xyz;
        double wf = 1.0 / fmax(dot(dv, dv), 1e-30);
        double3 wv = wf * dv;
        a00 += wv.x*dv.x; a01 += wv.x*dv.y; a02 += wv.x*dv.z;
        a11 += wv.y*dv.y; a12 += wv.y*dv.z; a22 += wv.z*dv.z;
        State df = r - l;
        bu += df.s1*wv; bv += df.s2*wv; bw += df.s3*wv;
        bdr += df.s0*wv; bdp += df.s4*wv;
    }
    double3 lu,lv,lw,ldr,ldp;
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
    g[8*i+3]=(float4)(convert_float3(t),0.0f);
    g[8*i+4]=(float4)(convert_float3(u),0.0f);
    g[8*i+5]=(float4)(convert_float3(v),0.0f);
    g[8*i+6]=(float4)((float)dr.x,(float)dr.y,(float)dr.z,0.0f);
    g[8*i+7]=(float4)((float)dp.x,(float)dp.y,(float)dp.z,0.0f);
    double mt=0, src=0, src2=0, F1=0;
    double strain2=2*(sq(u.x)+sq(v.y)+sq(w.z))+sq(u.y+v.x)+sq(u.z+w.x)+sq(v.z+w.y);
    double div=u.x+v.y+w.z;
    if(model==2){
        // Fully turbulent SA without trip terms (SA-noft2).
        double a=l.s5,chi=rho*a/m, fv1=1./(1.+pow(7.1/fmax(chi,1e-24),3.));
        double fv2=1.-chi/(1.+chi*fv1),ka2=0.41*0.41;
        double rot=length((double3)(w.y-v.z,u.z-w.x,v.x-u.y));
        double st=fmax(rot+a*fv2/(ka2*d*d),0.3*rot);
        double r=fmin(a/(fmax(st,1e-20)*ka2*d*d),10.);
        double gg=r+0.3*(pown(r,6)-r);
        double fw=gg*pow(65./(pown(gg,6)+64.),1./6.);
        double cw1=0.1355/ka2+1.622*1.5;
        mt=rho*a*fv1;
        src=rho*(0.1355*st*a+0.622*1.5*dot(k,k)-cw1*fw*sq(a/d));
    }
    if(model==3){
        double K=l.s5,W=l.s6, cd=fmax(2*rho*0.856*dot(k,o)/W,1e-20);
        double a=sqrt(K)/(0.09*W*d), b=500*m/(rho*d*d*W);
        F1=tanh(pown(fmin(fmax(a,b),4*rho*0.856*K/(cd*d*d)),4));
        double F2=tanh(sq(fmax(2*a,b)));
        mt=rho*0.31*K/fmax(0.31*W,sqrt(strain2)*F2);
        double P=clamp(mt*(strain2-2./3.*sq(div))-2./3.*rho*K*div,0.,10*0.09*rho*K*W);
        src=P-0.09*rho*K*W;
        src2=mix(0.44,5./9.,F1)*rho*P/fmax(mt,1e-30)-mix(0.0828,0.075,F1)*rho*W*W
             +2*(1-F1)*rho*0.856*dot(k,o)/W;
    }
    eddy[i]=(double4)(mt,src,src2,F1);
}
// Smooth Venkatakrishnan slope limiters in FP32 using exact face-centroid offsets r_if = 0.5*dx + skew.
kernel void limiters(global State *q,global int *ptr,global int *nb,global double4 *ds,
 global float4 *skew,global double *vol,global float4 *grad,global float8 *lim,float venkat_k){
    int i=get_global_id(0);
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
    float h = fmin(cbrt((float)vol[i]), 0.1f);
    float ebase = pown(venkat_k * h, 3);
    float uref = fmax(sqrt(u0*u0 + v0*v0 + w0*w0), 1.0f);
    float eps_r = ebase * fmax(r0*r0, 1e-4f);
    float eps_u = ebase * uref * uref;
    float eps_p = ebase * fmax(p0*p0, 1e-4f);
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
inline double3 g3(global float4 *g, int idx){
    float4 v = g[idx];
    return (double3)((double)v.x, (double)v.y, (double)v.z);
}
inline double3 viscous_grad(global float4 *g,int i,int k){
    if(k==2)return (double3)(g[8*i].w,g[8*i+1].w,g[8*i+2].w);
    return g3(g,8*i+(k==3?3:4+k));
}
inline double3 corr(global float4 *g,int i,int j,int k,double3 dx,double3 n,double dn,double diff){
    double3 v=viscous_grad(g,i,k);
    if(j>=0)v=0.5*(v+viscous_grad(g,j,k));
    return v+n*((diff-dot(v,dx))/dn);
}
kernel void residual(global State *q,global int *ptr,global int *nb,global double4 *nm,
 global double4 *ds,global float4 *skew,global double *vol,global double *wall,global float4 *grad,
 global float8 *lim,global State *freev,global double4 *eddy,global State *rhs,global float *diag,
 global float *off,global State *monitor,double nu,double suth,int model,double cfl,int order){
    int i=get_global_id(0);
    State l=prim(q[i]), sum=0,logv=0;
    double radius=0,ml=mu(l,nu,suth);
    double4 el=eddy[i];
    float8 li = order>=2 ? lim[i] : (float8)(0.0f);
    for(int f=ptr[i];f<ptr[i+1];++f){
        int j=nb[f];double3 n=nm[f].xyz,dx=ds[f].xyz;
        double A=nm[f].w,dn=ds[f].w,un=dot(l.s123,n);
        State r=j>=0?prim(q[j]):l;
        if(j==-1)r=*freev;
        double wave=fmax(fabs(un)+sqrt(G*l.s4/l.s0),fabs(dot(r.s123,n))+sqrt(G*r.s4/r.s0));
        State F=0;
        double pw=l.s4;
        if(WALL(j)||j==-4){
            pw=fmax(0.01*l.s4,l.s4+l.s0*un*wave);
            F.s123=pw*n;
            if(WALL(j)){
                r.s123=0; r.s5=0;
                if(model==3)r.s6=60*ml/(l.s0*0.075*dn*dn);
            }
        }else{
            // MUSCL with a common pressure-jump sensor on both sides of the face.
            State lf = l, rf = r;
            double jump = order>=2 ? fabs(l.s4-r.s4)/(l.s4+r.s4) : 0.;
            if(order>=2 && j>=0){
                double3 sk = (double3)((double)skew[f].x, (double)skew[f].y, (double)skew[f].z);
                double3 rif = 0.5 * dx + sk;
                double3 rjf = -0.5 * dx + sk;
                State dl = (State)(
                    (double)li.s0 * dot(g3(grad, 8*i+6), rif),
                    (double)li.s1 * dot(g3(grad, 8*i), rif),
                    (double)li.s2 * dot(g3(grad, 8*i+1), rif),
                    (double)li.s3 * dot(g3(grad, 8*i+2), rif),
                    (double)li.s4 * dot(g3(grad, 8*i+7), rif),
                    0.0, 0.0, 0.0
                );
                float8 lj = lim[j];
                State dr = (State)(
                    (double)lj.s0 * dot(g3(grad, 8*j+6), rjf),
                    (double)lj.s1 * dot(g3(grad, 8*j), rjf),
                    (double)lj.s2 * dot(g3(grad, 8*j+1), rjf),
                    (double)lj.s3 * dot(g3(grad, 8*j+2), rjf),
                    (double)lj.s4 * dot(g3(grad, 8*j+7), rjf),
                    0.0, 0.0, 0.0
                );
                // A bound relative to the smaller neighbour cannot protect a
                // cold donor. Limit its entire slope against its own state.
                double theta = fmax(0.,1.-2.*jump);
                double left = fmin(1.,0.5/fmax(1.e-30,fmax(fabs(dl.s0/l.s0),fabs(dl.s4/l.s4))));
                double right = fmin(1.,0.5/fmax(1.e-30,fmax(fabs(dr.s0/r.s0),fabs(dr.s4/r.s4))));
                lf=l+theta*left*dl;
                rf=r+theta*right*dr;
            }
            // Both owners use the same pressure-jump weight. Keep the
            // separate full-state HLLC fallback for inadmissible stars.
            F=hllc(lf,rf,n,wave);
            if(order>=2){
                F=mix(F,normal_llf(l,r,n,wave),fmin(1.,5.*jump));
            }
            if(j==-1){
                if(un>=sqrt(G*l.s4/l.s0)) F=flux(l,n);
                else if(dot(r.s123,n)<=-sqrt(G*r.s4/r.s0)) F=flux(r,n);
                logv.s4+=A*F.s0; logv.s5+=A*fabs(F.s0);
            }
        }
        double diff=0; double3 shear=0;
        if(model!=0 && (j>=0||WALL(j))){
            double m=j>=0?0.5*(ml+mu(r,nu,suth)):ml;
            double4 e=j>=0?0.5*(el+eddy[j]):(double4)(0.);
            double mt=e.x;
            double3 u=corr(grad,i,j,0,dx,n,dn,r.s1-l.s1);
            double3 v=corr(grad,i,j,1,dx,n,dn,r.s2-l.s2);
            double3 w=corr(grad,i,j,2,dx,n,dn,r.s3-l.s3);
            shear=(m+mt)*((double3)(dot(u,n),dot(v,n),dot(w,n))+n.x*u+n.y*v+n.z*w
                  -2./3.*(u.x+v.y+w.z)*n);
            if(j>=0){
                double3 t=corr(grad,i,j,3,dx,n,dn,r.s4/r.s0-l.s4/l.s0);
                F.s4-=dot(shear,0.5*(l.s123+r.s123))+3.5*(m/0.72+mt/0.9)*dot(t,n);
            }
            F.s123-=shear;
            double dk=model==2?1.5*(m+0.5*(l.s0*l.s5+r.s0*r.s5)):m+mt*mix(1.,0.85,e.w);
            double dw=m+mt*mix(0.856,0.5,e.w);
            if(model>=2)F.s5-=dk*(r.s5-l.s5)/dn;
            if(model==3)F.s6-=dw*(r.s6-l.s6)/dn;
            diff=fmax(2*(m+mt),dk)/(fmin(l.s0,r.s0)*dn);
        }
        if(j==-3){
            logv.s012+=A*((pw-P0)*n-shear);
            logv.s3-=A*shear.x;
            logv.s6=fmax(logv.s6,dn*sqrt(l.s0*length(shear-dot(shear,n)*n))/ml);
        }
        sum+=A*F;
        double coeff=A*(0.5*wave+diff);
        off[f]=j>=0?(float)coeff:0.0f;
        radius+=coeff;
    }
    sum.s56-=el.yz*vol[i];
    diag[i]=(float)(radius*(1.+1./cfl));
    rhs[i]=-sum;
    logv.s7=dot(sum.s0123,sum.s0123)+sq(sum.s4);
    monitor[i]=logv;
}

// FP32 two-level aggregation V-cycle preconditioner.
inline StateF to_f(State s){
    return (StateF)((float)s.s0,(float)s.s1,(float)s.s2,(float)s.s3,(float)s.s4,(float)s.s5,(float)s.s6,0.0f);
}
inline State to_d(StateF s){
    return (State)((double)s.s0,(double)s.s1,(double)s.s2,(double)s.s3,(double)s.s4,(double)s.s5,(double)s.s6,0.0);
}
inline StateF defect(int i,global int *ptr,global int *nb,global float *off,
                     global float *diag,global State *b,global StateF *x){
    StateF r=to_f(b[i])-diag[i]*x[i];
    for(int f=ptr[i];f<ptr[i+1];f++) if(nb[f]>=0)r+=off[f]*x[nb[f]];
    return r;
}
kernel void smooth(global int *ptr,global int *nb,global float *off,global float *diag,
 global State *b,global StateF *x,global StateF *y){
    int i=get_global_id(0);
    y[i]=x[i]+0.8f*defect(i,ptr,nb,off,diag,b,x)/diag[i];
}
kernel void coarse(global int *ptr,global int *nb,global float *off,global float *diag,
 global State *b,global StateF *x,global int *members,global int *group,
 global StateF *cx,global StateF *cy,int count){
    int k=get_global_id(0);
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
kernel void prolong(global StateF *x,global int *group,global StateF *cx){
    int i=get_global_id(0); x[i]+=cx[group[i]];
}
kernel void advance(global State *q,global StateF *dx,global double4 *eddy,global double *vol,
 global float *diag,global State *rhs,int model,int order,global int *flag){
    int i=get_global_id(0);
    State old=q[i],d=to_d(dx[i]);
    // Under-relax MUSCL corrections computed with a first-order scalar LHS.
    if(order>=2){
        d.s0123 *= 0.55;
        d.s4 *= 0.55;
    }
    double di = (double)diag[i];
    // Segregated diagonal turbulence update avoids restricting stiff wall sources.
    d.s56=rhs[i].s56/di;
    if(model>=2)d.s5/=1.+fmax(0.,-eddy[i].y)*vol[i]/(di*fmax(old.s5,1e-30));
    if(model==3)d.s6/=1.+2*fmax(0.,-eddy[i].z)*vol[i]/(di*old.s6);
    d.s56=clamp(d.s56,-0.5*old.s56,2.*old.s56);
    double a=1.;
    for(int k=0;k<16;k++,a*=0.5){
        State v=old+a*d;
        if(all(isfinite(v)) && v.s0>1e-7 && prim(v).s4>1e-7){
            if(model>=2)v.s5=fmax(v.s5,old.s5*0.05);
            if(model==3)v.s6=fmax(v.s6,old.s6*0.05);
            q[i]=v;
            if(k) atomic_inc(flag+1);
            return;
        }
    }
    atomic_or(flag,1);
}
"""
