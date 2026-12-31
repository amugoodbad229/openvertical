// The camera is orthographic. All positions are in glTF metres.
struct Object {
    pose: mat4x4f,
    tint: vec4f,
    center: vec4f,
    right: vec4f,
    up: vec4f,
    back: vec4f,
    plane: vec4f,
    more: vec4f, // how many corners are there yet
}
@group(0) @binding(0) var<storage,read> parts: array<Object>;
@group(0) @binding(1) var surface: texture_2d<f32>;
@group(0) @binding(2) var linear: sampler;
struct Vertex {
    @builtin(position) clip: vec4f,
    @location(0) normal: vec3f,
    @location(1) uv: vec2f,
    @location(2) edge: vec3f,
    @location(3) color: vec4f,
    @location(4) section: f32,
    @location(5) finish: vec3f,
}
@vertex fn project(@location(0) p: vec3f, @location(1) n: vec3f,
                   @location(2) uv: vec2f, @location(3) ao:f32, @builtin(vertex_index) v: u32,
                   @builtin(instance_index) i: u32) -> Vertex {
    let obj = parts[i];
    if f32(v) >= obj.more.x { return Vertex(vec4f(2,2,2,1),n,uv,vec3f(0),obj.tint,0,vec3f(0)); } // still to be made: outside the picture
    let world = obj.pose * vec4f(p,1);
    let delta = world.xyz - obj.center.xyz;
    let axis = mat3x3f(obj.right.xyz, obj.up.xyz, obj.back.xyz);
    let view = delta * axis;
    let scale = vec3f(obj.right.w,obj.up.w,-obj.back.w);
    let normal = (obj.pose * vec4f(n,0)).xyz * axis;
    var edge = vec3f(0);
    edge[v%3u]=1;
    let flags = u32(max(obj.tint.a, 0.));
    let bias = select(0., 0.00008, (flags & 4u) != 0u);
    return Vertex(vec4f(view*scale + vec3f(0,0,0.5 + bias),1),normal,uv,edge,obj.tint,dot(world,obj.plane),vec3f(vec2f(obj.center.w%256.,floor(obj.center.w/256.))/255.,ao));
}
fn clipped(v: Vertex) -> bool {
    let flags = u32(max(v.color.a, 0.));
    let wire = (flags & 1u) != 0u;
    let dist = v.edge / max(sqrt(dpdx(v.edge)*dpdx(v.edge)+dpdy(v.edge)*dpdy(v.edge)), vec3f(1e-9));
    return v.color.a < 0. || v.section > 0. || (wire && min(min(dist.x,dist.y),dist.z)>0.8);
}
fn flagged(v: Vertex, which: u32) -> bool { return (u32(max(v.color.a, 0.)) & which) != 0u; }
@fragment fn mask(v: Vertex) -> @location(0) vec4f {
    if clipped(v) || flagged(v, 16u) { discard; }
    return vec4f(0.);
}
@fragment fn paint(v: Vertex) -> @location(0) vec4f {
    let plain = textureSample(surface,linear,v.uv).rgb * v.color.rgb;
    if clipped(v) || flagged(v, 16u) { discard; }
    let albedo = plain;
    let clear = flagged(v, 2u);
    let front = v.normal.z >= 0.;
    let n = v.normal * select(-1.,1.,front) * inverseSqrt(max(dot(v.normal,v.normal),1e-16));
    let key = normalize(vec3f(-0.45,0.75,0.8));
    let fill = normalize(vec3f(0.9,-0.1,0.45));
    let h = normalize(key+vec3f(0,0,1));
    let side = select(0.58,1.,front || clear);
    let diffuse = (0.28 + 0.62*max(dot(n,key),0.) + 0.24*max(dot(n,fill),0.))*side;
    let metal = v.finish.x;
    let roughness = clamp(v.finish.y,0.06,1.0);
    let shine = (0.34-0.22*roughness)*pow(max(dot(n,h),0.),min(512.,10.9/(roughness*roughness)));
    let reflected = mix(vec3f(1),albedo,metal)*shine*(1.+metal);
    let alpha = select(1., 90./255., clear);
    return vec4f(albedo*(diffuse-0.16*(1.-v.finish.z))*(1.-0.2*metal)+reflected, alpha);
}
// What stands around a picked part is clear glass whose edges shine: what is inside or behind it stays in sight. The same in ui/.../Contour.tsx.
@fragment fn glass(v: Vertex) -> @location(0) vec4f {
    if clipped(v) || !flagged(v, 16u) { discard; }
    let rim = pow(1. - abs(v.normal.z) * inverseSqrt(max(dot(v.normal,v.normal),1e-16)), 2.2);
    return vec4f(mix(vec3f(0.05,0.24,0.32), vec3f(0.55,0.90,1.0), rim), mix(0.07, 0.62, rim));
}
// The picked parts in white, for the line around them.
@fragment fn shape(v: Vertex) -> @location(0) vec4f {
    if clipped(v) || !flagged(v, 8u) { discard; }
    return vec4f(1);
}
struct Sheet { @builtin(position) at: vec4f, @location(0) @interpolate(flat) dense: f32 }
// Three corners cover the picture. Which instance it is says how many pixels of the picture make one of the screen.
@vertex fn sheet(@builtin(vertex_index) v: u32, @builtin(instance_index) dense: u32) -> Sheet {
    return Sheet(vec4f(f32((v << 1u) & 2u) * 2. - 1., f32(v & 2u) * 2. - 1., 0, 1), f32(dense));
}
fn around(at: vec2f, r: f32) -> f32 {
    var most = 0.;
    let size = vec2f(textureDimensions(surface));
    for (var i = 0; i < 16; i++) { let a = f32(i) * 0.3926991; most = max(most, textureSampleLevel(surface, linear, (at + vec2f(cos(a), sin(a)) * r) / size, 0.).r); }
    return most;
}
const CONTOUR = vec3f(1, 0.14413, 0.66539); // #ff6ad5
@fragment fn contour(v: Sheet) -> @location(0) vec4f {
    let inside = textureLoad(surface, vec2u(v.at.xy), 0).r;
    let line = max(around(v.at.xy, v.dense), around(v.at.xy, 2. * v.dense));
    let glow = (around(v.at.xy, 4. * v.dense) + around(v.at.xy, 7. * v.dense)) * 0.13;
    return vec4f(CONTOUR, (1. - inside) * max(line, glow));
}
