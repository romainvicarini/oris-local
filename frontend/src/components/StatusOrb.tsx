import { useEffect, useRef } from "react";
import type { Mode } from "../data/console";

// Latitude rings are staggered to form a triangular surface with a visible far hemisphere.
export function StatusOrb({ mode }: { mode: Mode }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!,
      ctx = canvas.getContext("2d")!;
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const rings = Array.from({ length: 46 }, (_, j) => {
      const lat = Math.PI * ((j + 0.5) / 46 - 0.5),
        count = Math.max(4, Math.round(142 * Math.cos(lat)));
      return Array.from({ length: count }, (_, i) => {
        const angle = (2 * Math.PI * (i + (j % 2) * 0.5)) / count;
        return [
          Math.cos(lat) * Math.cos(angle),
          Math.sin(lat),
          Math.cos(lat) * Math.sin(angle),
        ];
      });
    });
    const neurons = Array.from({ length: 68 }, (_, i) => {
      const y = 1 - (2 * (i + 0.5)) / 68,
        r = Math.sqrt(1 - y * y),
        angle = i * 2.399963;
      return [Math.cos(angle) * r, y, Math.sin(angle) * r];
    });
    const edges = neurons.flatMap(([x, y, z], i) =>
      neurons.flatMap(([u, v, w], j) =>
        j > i && (x - u) ** 2 + (y - v) ** 2 + (z - w) ** 2 < 0.257
          ? [[i, j]]
          : [],
      ),
    );
    let frame = 0,
      last = -100,
      rotation = 0;
    function draw(ms: number) {
      if (ms - last < 48 && !motion.matches) {
        frame = requestAnimationFrame(draw);
        return;
      }
      rotation += motion.matches
        ? 0
        : Math.min(100, ms - last) *
          (mode === "executing" ? 0.00015 : 0.000045);
      last = ms;
      const size = canvas.clientWidth,
        dpr = Math.min(devicePixelRatio, 2);
      if (!size) return;
      if (canvas.width !== Math.round(size * dpr)) {
        canvas.width = canvas.height = Math.round(size * dpr);
      }
      ctx.setTransform((dpr * size) / 400, 0, 0, (dpr * size) / 400, 0, 0);
      ctx.clearRect(0, 0, 400, 400);
      const tint = mode === "executing" ? "156,139,255" : "54,224,246";
      const glow = ctx.createRadialGradient(200, 200, 60, 200, 200, 192);
      glow.addColorStop(0, "rgba(8,50,73,.12)");
      glow.addColorStop(0.52, "rgba(" + tint + ",.13)");
      glow.addColorStop(0.61, "rgba(" + tint + ",.25)");
      glow.addColorStop(0.75, "rgba(" + tint + ",.045)");
      glow.addColorStop(1, "transparent");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, 400, 400);
      const a = Math.cos(rotation),
        b = Math.sin(rotation),
        tilt = 0.29;
      for (const ring of rings) {
        for (const [x, y, z] of ring) {
          const u = x * a - z * b,
            v = z * a + x * b,
            l = y * Math.cos(tilt) - v * Math.sin(tilt),
            depth = v * Math.cos(tilt) + y * Math.sin(tilt);
          const px = 200 + 138 * (u * 0.96 - l * 0.28),
            py = 200 + 138 * (u * 0.28 + l * 0.96);
          const bright = 0.19 + 0.76 * Math.pow(Math.abs(depth), 0.55);
          ctx.fillStyle =
            depth > 0
              ? "rgba(" + tint + "," + bright + ")"
              : "rgba(45,141,177,.25)";
          const dot = depth > 0 ? 1.45 : 1;
          ctx.fillRect(px, py, dot, dot);
        }
      }
      const dots = neurons.map(([x, y, z]) => {
        const u = x * a - z * b,
          v = z * a + x * b,
          l = y * Math.cos(tilt) - v * Math.sin(tilt);
        return [
          200 + 149 * (u * 0.96 - l * 0.28),
          200 + 149 * (u * 0.28 + l * 0.96),
          v * Math.cos(tilt) + y * Math.sin(tilt),
        ];
      });
      for (const [i, j] of edges) {
        const [x, y, d] = dots[i],
          [u, v, w] = dots[j];
        ctx.strokeStyle =
          "rgba(" +
          tint +
          "," +
          (d + w > 0 ? 0.31 + 0.22 * (d + w) : 0.075) +
          ")";
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(u, v);
        ctx.lineWidth = 0.9;
        ctx.stroke();
      }
      dots.forEach(([x, y, d], i) => {
        if (d < -0.1) return;
        const pulse = motion.matches
          ? 1
          : 0.86 + 0.14 * Math.sin(ms * 0.0016 + i);
        const radius = (5 + d * 7) * pulse,
          halo = ctx.createRadialGradient(x, y, 0, x, y, radius);
        halo.addColorStop(0, "rgba(" + tint + ",.9)");
        halo.addColorStop(0.22, "rgba(" + tint + ",.55)");
        halo.addColorStop(1, "transparent");
        ctx.fillStyle = halo;
        ctx.fillRect(x - radius, y - radius, 2 * radius, 2 * radius);
        ctx.beginPath();
        ctx.arc(x, y, 1 + d * 1.3, 0, 7);
        ctx.fillStyle = "#cdffff";
        ctx.fill();
      });
      for (const [rx, ry, angle] of [
        [178, 54, -0.38],
        [165, 151, -0.65],
        [151, 162, 0.4],
      ]) {
        ctx.beginPath();
        ctx.ellipse(200, 200, rx, ry, angle, 0, 2 * Math.PI);
        ctx.strokeStyle = "rgba(" + tint + ",.32)";
        ctx.lineWidth = 0.8;
        ctx.stroke();
        const t = rotation * 3 + angle * 5,
          xx = rx * Math.cos(t),
          yy = ry * Math.sin(t);
        ctx.beginPath();
        ctx.arc(
          200 + xx * Math.cos(angle) - yy * Math.sin(angle),
          200 + xx * Math.sin(angle) + yy * Math.cos(angle),
          2.4,
          0,
          7,
        );
        ctx.fillStyle = "#a3fcff";
        ctx.fill();
      }
      if (!motion.matches && !document.hidden)
        frame = requestAnimationFrame(draw);
    }
    function restart() {
      cancelAnimationFrame(frame);
      last = -100;
      if (!document.hidden) draw(performance.now());
    }
    const observer = new ResizeObserver(restart);
    observer.observe(canvas);
    motion.addEventListener("change", restart);
    document.addEventListener("visibilitychange", restart);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      motion.removeEventListener("change", restart);
      document.removeEventListener("visibilitychange", restart);
    };
  }, [mode]);
  return (
    <canvas
      ref={ref}
      className="orb"
      aria-label="Globe neuronal ORIS"
      role="img"
    />
  );
}
