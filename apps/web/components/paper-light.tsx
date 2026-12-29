"use client";

import { useEffect, useRef } from "react";

/**
 * Fine paper with soft folds, and one slow light moving across it. Used in two places only:
 * beside the sign-in form, and on the receipt while it is being read.
 *
 * It is a single small WebGL shader. It draws at half resolution with the pixel ratio capped at 1,
 * at most 30 frames a second, starts only once the page is idle, pauses when the tab is hidden or
 * it is off screen, and cleans up when it leaves. Where WebGL is missing, motion is reduced, or the
 * frames come too slowly, it draws nothing and the still CSS surface underneath stays.
 */

const VERTEX = `
attribute vec2 p;
void main() { gl_Position = vec4(p, 0.0, 1.0); }
`;

const FRAGMENT = `
precision mediump float;
uniform vec2 u_res;
uniform float u_time;
uniform vec2 u_pointer;
uniform vec3 u_base;
uniform vec3 u_soft;
uniform vec3 u_accent;
uniform float u_glow;
uniform float u_strength;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
}
float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  for (int i = 0; i < 3; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; }
  return v;
}
// The paper's surface: a few wide, slow folds with a little fibre.
float height(vec2 p, float t) {
  vec2 q = p + 0.18 * vec2(fbm(p * 1.1 + t), fbm(p * 1.1 - t + 3.7));
  return 0.5 * sin(q.x * 3.4 + q.y * 2.0 + t) + 0.35 * sin(q.y * 3.8 - q.x * 1.6 - t * 0.7) + 0.012 * fbm(p * 14.0);
}
void main() {
  vec2 uv = gl_FragCoord.xy / u_res;
  vec2 p = vec2(uv.x * u_res.x / u_res.y, uv.y);
  float t = u_time * 0.05;
  float e = 0.02;
  float h = height(p, t);
  vec3 n = normalize(vec3(-(height(p + vec2(e, 0.0), t) - h) / e, -(height(p + vec2(0.0, e), t) - h) / e, 2.2));
  // One soft light from the top right, drifting slowly; the pointer moves it very slightly.
  vec3 light = normalize(vec3(0.55 + 0.25 * sin(t * 1.7) + u_pointer.x * 0.15, 0.7 + 0.15 * cos(t * 1.3) + u_pointer.y * 0.1, 1.0));
  float diffuse = dot(n, light);
  vec3 colour = mix(u_soft, u_base, smoothstep(0.0, 1.1, (1.0 - uv.x) * 0.6 + (1.0 - uv.y) * 0.7));
  colour *= 1.0 + u_strength * 0.16 * clamp(diffuse - 0.8, -0.12, 0.2);
  colour += u_strength * 0.07 * pow(max(diffuse, 0.0), 10.0);
  colour = mix(colour, u_accent, u_glow * smoothstep(0.9, 0.0, distance(uv, vec2(0.95, 1.0))));
  colour += (hash(gl_FragCoord.xy + u_time) - 0.5) * 0.012;
  gl_FragColor = vec4(colour, 1.0);
}
`;

type Look = "entry" | "reading";

function colourOf(element: HTMLElement, value: string): [number, number, number] {
  element.style.color = value;
  const match = getComputedStyle(element).color.match(/[\d.]+/g) ?? ["0", "0", "0"];
  return [Number(match[0]) / 255, Number(match[1]) / 255, Number(match[2]) / 255];
}

export function PaperLight({ look }: { look: Look }) {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    let stopped = false;
    let frame = 0;
    let gl: WebGLRenderingContext | null = null;
    let cleanup = () => {};

    const start = () => {
      if (stopped) return;
      gl = element.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power" });
      if (!gl) return;
      const shader = (kind: number, source: string) => {
        const made = gl!.createShader(kind)!;
        gl!.shaderSource(made, source);
        gl!.compileShader(made);
        return made;
      };
      const program = gl.createProgram()!;
      gl.attachShader(program, shader(gl.VERTEX_SHADER, VERTEX));
      gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAGMENT));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
      gl.useProgram(program);
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      const position = gl.getAttribLocation(program, "p");
      gl.enableVertexAttribArray(position);
      gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
      const at = (name: string) => gl!.getUniformLocation(program, name);
      const u = {
        res: at("u_res"),
        time: at("u_time"),
        pointer: at("u_pointer"),
        base: at("u_base"),
        soft: at("u_soft"),
        accent: at("u_accent"),
        glow: at("u_glow"),
        strength: at("u_strength"),
      };

      // Colours come from the design tokens, so light and dark both match.
      const dark = matchMedia("(prefers-color-scheme: dark)");
      const paint = () => {
        const reading = look === "reading";
        gl!.uniform3fv(u.base, colourOf(element, reading ? "#fefefc" : "var(--sp-canvas)"));
        gl!.uniform3fv(u.soft, colourOf(element, reading ? "#f7efe8" : "var(--sp-accent-soft)"));
        gl!.uniform3fv(u.accent, colourOf(element, "var(--sp-accent)"));
        gl!.uniform1f(u.glow, reading ? 0.04 : 0.14);
        gl!.uniform1f(u.strength, reading || !dark.matches ? 1 : 0.35);
      };
      paint();
      dark.addEventListener("change", paint);

      // Half resolution, never more than one pixel per CSS pixel.
      const size = () => {
        const ratio = Math.min(1, devicePixelRatio) * 0.5;
        element.width = Math.max(1, Math.round(element.clientWidth * ratio));
        element.height = Math.max(1, Math.round(element.clientHeight * ratio));
        gl!.viewport(0, 0, element.width, element.height);
        gl!.uniform2f(u.res, element.width, element.height);
      };
      size();
      const resized = new ResizeObserver(size);
      resized.observe(element);

      const pointer = { x: 0, y: 0 };
      const moved = (event: PointerEvent) => {
        const box = element.getBoundingClientRect();
        pointer.x = ((event.clientX - box.left) / box.width - 0.5) * 2;
        pointer.y = -((event.clientY - box.top) / box.height - 0.5) * 2;
      };
      if (look === "entry") addEventListener("pointermove", moved);

      // Pause when the tab is hidden or the surface is off screen.
      let visible = true;
      const seen = new IntersectionObserver(([entry]) => {
        visible = entry?.isIntersecting ?? true;
        if (visible) loop();
      });
      seen.observe(element);
      const tab = () => !document.hidden && loop();
      document.addEventListener("visibilitychange", tab);

      const began = performance.now();
      let last = 0;
      let drawn = 0;
      let slow = 0;
      let running = false;
      const draw = (now: number) => {
        running = false;
        if (stopped || document.hidden || !visible) return;
        if (now - last >= 33) {
          // On a machine that can't keep up, stop and leave the still surface.
          if (last && now - last > 70) slow += 1;
          if (drawn > 30 && slow > drawn * 0.5) {
            element.style.opacity = "0";
            element.parentElement?.classList.remove("lit");
            stopped = true;
            return;
          }
          last = now;
          gl!.uniform1f(u.time, (now - began) / 1000);
          gl!.uniform2f(u.pointer, pointer.x, pointer.y);
          gl!.drawArrays(gl!.TRIANGLES, 0, 3);
          drawn += 1;
          if (drawn === 1) {
            element.style.opacity = "1";
            element.parentElement?.classList.add("lit");
          }
        }
        loop();
      };
      function loop() {
        if (running || stopped) return;
        running = true;
        frame = requestAnimationFrame(draw);
      }
      loop();

      cleanup = () => {
        cancelAnimationFrame(frame);
        resized.disconnect();
        seen.disconnect();
        dark.removeEventListener("change", paint);
        removeEventListener("pointermove", moved);
        document.removeEventListener("visibilitychange", tab);
        gl?.getExtension("WEBGL_lose_context")?.loseContext();
        element.parentElement?.classList.remove("lit");
      };
    };

    // Start once the page is usable, so it never delays sign-in or an upload.
    const idle = typeof requestIdleCallback === "function";
    const waiting = idle ? requestIdleCallback(start, { timeout: 1200 }) : setTimeout(start, 400);
    return () => {
      stopped = true;
      if (idle) cancelIdleCallback(waiting as number);
      else clearTimeout(waiting);
      cleanup();
    };
  }, [look]);

  return <canvas ref={canvas} className="paper-light" aria-hidden />;
}
