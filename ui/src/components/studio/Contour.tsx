import { useEffect, useMemo } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import { Color, HalfFloatType, Mesh, MeshBasicMaterial, MeshLambertMaterial, OrthographicCamera, PlaneGeometry, Scene, ShaderMaterial, Vector2, WebGLRenderTarget, type Object3D, type Plane } from "three";

/** What stands out in a view: --color-contour in index.css, and CONTOUR in desktop/src/surface.wgsl. */
export const CONTOUR = new Color("#ff6ad5");
const LAYER = 7;

/** Everything around a picked part, as clear glass whose edges shine: what is inside or behind it stays in sight. */
export function glass() {
  const material = new MeshLambertMaterial({ transparent: true, depthWrite: false });
  material.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace("#include <opaque_fragment>", `
      float rim = pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 2.2);
      outgoingLight = mix(vec3(0.05, 0.24, 0.32), vec3(0.55, 0.90, 1.0), rim);
      diffuseColor.a = mix(0.07, 0.62, rim);
      #include <opaque_fragment>`);
  };
  return material;
}

/** A line around `lit` parts, over everything that stands in front of them. */
export function Contour({ scene, lit, named, cut, alone }: { scene: Object3D; lit: Set<string>; named: (mesh: Object3D) => string; cut: Plane | null; /** Nothing else draws the view. */ alone: boolean }) {
  const { gl, camera, scene: root } = useThree();
  const flat = useMemo(() => new MeshBasicMaterial({ color: "#fff" }), []);
  const page = useMemo(() => {
    const mask = new WebGLRenderTarget(1, 1, { samples: 4, type: HalfFloatType });
    const material = new ShaderMaterial({
      transparent: true, depthTest: false, depthWrite: false, uniforms: { mask: { value: mask.texture }, step: { value: new Vector2() }, color: { value: CONTOUR } },
      vertexShader: "varying vec2 at; void main() { at = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }",
      fragmentShader: `uniform sampler2D mask; uniform vec2 step; uniform vec3 color; varying vec2 at;
        float around(float r) { float most = 0.0; for (int i = 0; i < 16; i++) { float a = float(i) * 0.3926991; most = max(most, texture2D(mask, at + vec2(cos(a), sin(a)) * r * step).r); } return most; }
        void main() { float inside = texture2D(mask, at).r; float line = max(around(1.0), around(2.0)), glow = (around(4.0) + around(7.0)) * 0.13;
          gl_FragColor = vec4(color, (1.0 - inside) * max(line, glow));
          #include <colorspace_fragment>
        }`,
    });
    const sheet = new Scene(); sheet.add(new Mesh(new PlaneGeometry(2, 2), material));
    return { mask, material, sheet, eye: new OrthographicCamera() };
  }, []);
  useEffect(() => () => { page.mask.dispose(); page.material.dispose(); flat.dispose(); }, [page, flat]);
  useEffect(() => {
    const found: Object3D[] = [];
    scene.traverse((node) => { if ((node as Mesh).isMesh && lit.has(named(node))) { node.layers.enable(LAYER); found.push(node); } });
    return () => found.forEach((node) => node.layers.disable(LAYER));
  }, [scene, lit, named]);
  const size = useMemo(() => new Vector2(), []);
  const draw = () => {
    gl.getDrawingBufferSize(size);
    if (page.mask.width !== size.x || page.mask.height !== size.y) page.mask.setSize(size.x, size.y);
    page.material.uniforms.step.value.set(gl.getPixelRatio() / size.x, gl.getPixelRatio() / size.y);
    flat.clippingPlanes = cut ? [cut] : [];
    const seen = camera.layers.mask, clears = gl.autoClear;
    camera.layers.set(LAYER); root.overrideMaterial = flat; gl.autoClear = true;
    gl.setRenderTarget(page.mask); gl.render(root, camera); gl.setRenderTarget(null);
    camera.layers.mask = seen; root.overrideMaterial = null; gl.autoClear = false;
    gl.render(page.sheet, page.eye);
    gl.autoClear = clears;
  };
  useEffect(() => { root.userData.contour = draw; return () => { delete root.userData.contour; }; }); // for a picture that is saved
  useFrame(() => { if (alone) gl.render(root, camera); draw(); }, 2); // after the view itself and the small axes in its corner
  return null;
}
