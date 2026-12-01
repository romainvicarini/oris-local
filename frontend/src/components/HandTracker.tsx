import { useEffect, useRef, useState } from "react";
import { api, live } from "../data/console";
type Suivi = { points?: number[][]; geste?: string; diagnostic?: string; erreur?: string };
// Un doigt par chaîne : pouce, index, majeur, annulaire, auriculaire, bord de la paume.
const DOIGTS = [
  [0, 1, 2, 3, 4],
  [0, 5, 6, 7, 8],
  [5, 9, 10, 11, 12],
  [9, 13, 14, 15, 16],
  [13, 17, 18, 19, 20],
  [17, 0],
];
function tracer(canvas: HTMLCanvasElement, points?: number[][]) {
  const dpr = window.devicePixelRatio || 1,
    w = canvas.clientWidth,
    h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const c = canvas.getContext("2d")!;
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, w, h);
  if (!points || points.length < 21) return;
  // Légère perspective (z en mètres), image en miroir comme dans un miroir réel.
  const p = points.map(([x, y, z]) => [-x / (1 + z * 2), y / (1 + z * 2), z]),
    xs = p.map((q) => q[0]),
    ys = p.map((q) => q[1]),
    milieu = (a: number[]) => (Math.min(...a) + Math.max(...a)) / 2,
    k = Math.min(
      w / (Math.max(...xs) - Math.min(...xs) + 0.03),
      h / (Math.max(...ys) - Math.min(...ys) + 0.03),
    ),
    pts = p.map(([x, y, z]) => [
      w / 2 + (x - milieu(xs)) * k,
      h / 2 + (y - milieu(ys)) * k,
      z,
    ]);
  c.lineWidth = Math.max(2, w / 110);
  c.lineCap = c.lineJoin = "round";
  c.strokeStyle = "#4293ad";
  c.shadowColor = "#48d9df";
  c.shadowBlur = 8;
  for (const chaine of DOIGTS) {
    c.beginPath();
    chaine.forEach((n, i) => c[i ? "lineTo" : "moveTo"](pts[n][0], pts[n][1]));
    c.stroke();
  }
  c.fillStyle = "#91f6ff";
  for (const [x, y, z] of pts) {
    c.beginPath();
    c.arc(x, y, Math.max(2.2, w * 0.012 * (1 - z * 6)), 0, 2 * Math.PI);
    c.fill();
  }
}
/** Main suivie par la caméra : articulations et os, mis à jour ~12 fois par seconde tant que la caméra est active. */
export function HandTracker({ active }: { active: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null),
    [legende, setLegende] = useState("Recherche de la main…");
  useEffect(() => {
    if (!live || !active) return;
    let stop = false,
      timer = 0;
    async function suivre() {
      let s: Suivi = {};
      try {
        if (!document.hidden) s = await api<Suivi>("main");
      } catch {
        s = { erreur: "Suivi indisponible" };
      }
      if (stop) return;
      if (canvas.current) tracer(canvas.current, s.points);
      setLegende(
        s.erreur || s.diagnostic ||
          (s.points?.length ? s.geste || "Main détectée" : "Aucune main détectée"),
      );
      timer = window.setTimeout(suivre, document.hidden ? 700 : 85);
    }
    void suivre();
    return () => {
      stop = true;
      clearTimeout(timer);
      if (canvas.current) tracer(canvas.current);
    };
  }, [active]);
  return (
    <>
    <div className="lens-stage online hand">
      <canvas ref={canvas} aria-label="Suivi de la main" />
      <small className="hand-caption">{legende}</small>
    </div>

    </>
  );
}

export function GestureHelp(){return (
    <details>
      <summary>Gestes et raccourcis</summary>
      <p>Pour associer un mouvement à une action, ouvre « Créer un signe », choisis son action et enregistre dix répétitions.</p>
      <p>F8 · Calibrer les coins<br />F9 · Créer et éditer mes signes</p>
    </details>
);}
