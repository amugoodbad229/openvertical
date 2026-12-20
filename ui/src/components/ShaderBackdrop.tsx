import { useEffect, useRef } from "react";

const VERTEX_SOURCE = [
  "#version 300 es",
  "in vec2 aPos;",
  "void main() {",
  "  gl_Position = vec4(aPos, 0.0, 1.0);",
  "}",
].join("\n");

const FRAGMENT_SOURCE = [
  "#version 300 es",
  "precision highp float;",
  "out vec4 fragColor;",
  "uniform vec2 uResolution;",
  "uniform float uTime;",
  "",
  "float hash21(vec2 p) {",
  "  p = fract(p * vec2(123.34, 456.21));",
  "  p += dot(p, p + 45.32);",
  "  return fract(p.x * p.y);",
  "}",
  "",
  "float noise(vec2 p) {",
  "  vec2 i = floor(p);",
  "  vec2 f = fract(p);",
  "  vec2 u = f * f * (3.0 - 2.0 * f);",
  "  return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),",
  "             mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x), u.y);",
  "}",
  "",
  "float fbm(vec2 p) {",
  "  float value = 0.0;",
  "  float amp = 0.5;",
  "  mat2 rot = mat2(0.8, -0.6, 0.6, 0.8);",
  "  for (int i = 0; i < 4; i++) {",
  "    value += amp * noise(p);",
  "    p = rot * p * 2.03 + 11.7;",
  "    amp *= 0.5;",
  "  }",
  "  return value;",
  "}",
  "",
  "void main() {",
  "  vec2 uv = gl_FragCoord.xy / uResolution.xy;",
  "  vec2 aspect = vec2(uResolution.x / uResolution.y, 1.0);",
  "  vec2 p = (uv - 0.5) * aspect * 3.2;",
  "  float drift = uTime * 0.012;",
  "  vec2 warp = vec2(",
  "    fbm(p * 1.15 + vec2(drift, -drift * 0.6)),",
  "    fbm(p * 1.15 + vec2(4.2 - drift * 0.4, 1.7 + drift * 0.7))",
  "  );",
  "  float field = fbm(p + (warp - 0.5) * 1.35 + vec2(0.0, drift * 0.3));",
  "  float contour = abs(fract(field * 9.0) - 0.5);",
  "  float line = 1.0 - smoothstep(0.0, fwidth(field * 9.0) * 1.15, contour);",
  "  float fine = 1.0 - smoothstep(0.0, fwidth(field * 27.0) * 1.1, abs(fract(field * 27.0) - 0.5));",
  "  vec3 base = mix(vec3(0.047, 0.047, 0.041), vec3(0.086, 0.083, 0.071), smoothstep(0.0, 1.0, uv.y));",
  "  vec3 copper = vec3(0.64, 0.35, 0.19);",
  "  vec3 ash = vec3(0.45, 0.43, 0.37);",
  "  vec3 color = base;",
  "  color = mix(color, copper, line * 0.11 + fine * 0.025);",
  "  color = mix(color, ash, warp.x * 0.035);",
  "  float vignette = 1.0 - 0.34 * smoothstep(0.25, 0.95, length((uv - 0.5) * vec2(1.05, 1.15)));",
  "  color *= vignette;",
  "  color += (hash21(gl_FragCoord.xy + uTime) - 0.5) * 0.012;",
  "  fragColor = vec4(color, 1.0);",
  "}",
].join("\n");

function compile(gl: WebGL2RenderingContext, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

export function ShaderBackdrop() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", {
      antialias: false,
      alpha: false,
      depth: false,
      stencil: false,
      powerPreference: "low-power",
    });
    if (!gl) return;

    const vertex = compile(gl, gl.VERTEX_SHADER, VERTEX_SOURCE);
    const fragment = compile(gl, gl.FRAGMENT_SHADER, FRAGMENT_SOURCE);
    if (!vertex || !fragment) return;
    const program = gl.createProgram();
    if (!program) return;
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      gl.deleteProgram(program);
      gl.deleteShader(vertex);
      gl.deleteShader(fragment);
      return;
    }

    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "aPos");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

    const resolution = gl.getUniformLocation(program, "uResolution");
    const time = gl.getUniformLocation(program, "uTime");
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let disposed = false;
    const started = performance.now();

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      const width = Math.max(1, Math.floor(canvas.clientWidth * dpr));
      const height = Math.max(1, Math.floor(canvas.clientHeight * dpr));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, width, height);
    };

    const draw = (now: number) => {
      if (disposed) return;
      resize();
      gl.useProgram(program);
      gl.uniform2f(resolution, canvas.width, canvas.height);
      gl.uniform1f(time, reduceMotion ? 0 : (now - started) / 1000);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (!reduceMotion && !document.hidden) {
        raf = requestAnimationFrame(draw);
      }
    };

    const onVisibility = () => {
      cancelAnimationFrame(raf);
      if (!document.hidden) raf = requestAnimationFrame(draw);
    };
    const onResize = () => {
      if (reduceMotion || document.hidden) draw(performance.now());
    };

    const observer = new ResizeObserver(onResize);
    observer.observe(canvas);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("resize", onResize);
    raf = requestAnimationFrame(draw);

    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("resize", onResize);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      gl.deleteShader(vertex);
      gl.deleteShader(fragment);
    };
  }, []);

  return <canvas ref={canvasRef} className="ov-shader" aria-hidden="true" />;
}
