import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  live,
  post,
  samples,
  sampleWeather,
  type Row,
  type Source,
  type Weather,
} from "../data/console";
export function useConsole() {
  const [rows, setRows] = useState<Record<Source, Row[]>>(
      live
        ? { agenda: [], taches: [], suivi: [], mails: [], whatsapp: [] }
        : structuredClone(samples),
    ),
    [errors, setErrors] = useState<Record<string, string>>({}),
    [weather, setWeather] = useState<Weather | undefined>(
      live ? undefined : sampleWeather,
    );
  const [mute, setMute] = useState(true),
    [quiet, setQuiet] = useState(false),
    [camera, setCamera] = useState(false),
    [hotkey,setHotkey]=useState(false),
    [listening, setListening] = useState(false),
    [busyControl, setBusyControl] = useState(false);
  const [notice, setNotice] = useState(""),
    [notifications, setNotifications] = useState<string[]>([]),
    [mem, setMem] = useState<Row[]>(
      live
        ? []
        : [
            {
              titre: "Préférence de travail",
              detail: "Garder les matinées disponibles pour la conception.",
            },
          ],
    ),
    [routines, setRoutines] = useState<Row[]>(
      live
        ? []
        : [
            { titre: "Briefing du matin", detail: "08:00 · Chaque jour" },
            { titre: "Revue de la semaine", detail: "17:30 · Vendredi" },
          ],
    );
  const silent = useRef(false),
    lock = useRef(false);
  const refresh = useCallback(async () => {
    if (!live) return;
    async function load<T>(key: string, url: string, set: (v: T) => void) {
      try {
        set(await api<T>(url));
        setErrors((e) => ({ ...e, [key]: "" }));
      } catch (e) {
        setErrors((p) => ({ ...p, [key]: String((e as Error).message) }));
      }
    }
    await Promise.all([
      ...Object.keys(samples).map((k) =>
        load<Row[]>(k, "modules/" + k, (data) =>
          setRows((prev) => ({
            ...prev,
            [k]: data.map((r) => ({
              ...r,
              time: k === "agenda" ? r.detail.split(" · ")[1] : r.time,
              done:
                k === "taches" &&
                (r.fait ?? /termin|fait|done/i.test(r.detail)),
            })),
          })),
        ),
      ),
      load<Weather>("weather", "meteo/carte", setWeather),
      load<{ categorie: string; contenu: string }[]>("mem", "memoire", (data) =>
        setMem(data.map((x) => ({ titre: x.categorie, detail: x.contenu }))),
      ),
      load<{ texte: string; echeance: string; statut: string }[]>(
        "routines",
        "rappels",
        (data) =>
          setRoutines(
            data.map((x) => ({
              titre: x.texte,
              detail: x.echeance + " · " + x.statut,
            })),
          ),
      ),
      load<{ titre: string; texte: string }[]>(
        "notifications",
        "notifs?depuis=0",
        (data) => setNotifications(data.map((x) => x.titre + " — " + x.texte)),
      ),
    ]);
  }, []);
  useEffect(() => {
    if (!live) return;
    void refresh();
    const id = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 60000);
    return () => clearInterval(id);
  }, [refresh]);
  useEffect(() => {
    if (!live) return;
    let disposed = false,
      polling = false;
    async function poll() {
      if (polling || lock.current) return;
      polling = true;
      try {
        const [p, s] = await Promise.all([
          api<{ coupe: boolean; ecoute: boolean }>(
            "presence?visible=" +
              !document.hidden +
              "&silencieux=" +
              silent.current,
            post(),
          ),
          api<{ mode: { discret: boolean }; gestes: boolean; edition_gestes?:number; ecoute_raccourci?:{active:boolean} }>("etat"),
        ]);
        if (!disposed && !lock.current) {
          setMute(p.coupe);
          setListening(p.ecoute && !p.coupe);
          setQuiet(s.mode.discret);
          setCamera(s.gestes);
          setHotkey(!!s.ecoute_raccourci?.active);
          if(s.edition_gestes && Date.now()/1000-s.edition_gestes<10 && sessionStorage.getItem("oris.gesture.edit")!==String(s.edition_gestes)){
            sessionStorage.setItem("oris.gesture.edit",String(s.edition_gestes));
            location.hash="Vision";
          }
        }
      } catch (e) {
        if (!disposed) setNotice((e as Error).message);
      } finally {
        polling = false;
      }
    }
    void poll();
    const id = setInterval(poll, 4500);
    document.addEventListener("visibilitychange", poll);
    return () => {
      disposed = true;
      clearInterval(id);
      document.removeEventListener("visibilitychange", poll);
    };
  }, []);
  async function control(k: string) {
    if (lock.current) return;
    lock.current = true;
    setBusyControl(true);
    try {
      if(k==="raccourci"){
        setHotkey(live?(await api<{active:boolean}>("ecoute",post({active:!hotkey}))).active:!hotkey);
      }
      if (k === "micro") {
        const next = !mute;
        if (live) await api("micro?coupe=" + next, post());
        setMute(next);
        setListening(!live && !next);
      }
      if (k === "discret") {
        const next = !quiet;
        if (live) await api("mode", post({ discret: next }));
        setQuiet(next);
      }
      if (k === "camera") {
        const active = live
          ? (
              await api<{ active: boolean }>(
                "gestes",
                post({ active: !camera }),
              )
            ).active
          : !camera;
        setCamera(active);
      }
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      lock.current = false;
      setBusyControl(false);
    }
  }
  // Une seule liste de tâches alimente l'accueil et l'agenda : cocher ici les met à jour partout.
  async function task(row: Row) {
    const fait = !row.done,
      same = (r: Row) => (row.id ? r.id === row.id : r.titre === row.titre);
    setRows((p) => ({
      ...p,
      taches: p.taches.map((r) => (same(r) ? { ...r, done: fait } : r)),
    }));
    if (!live) return;
    try {
      await api(
        "taches/statut",
        post({ id: row.id, source: row.source ?? "notion", fait }),
      );
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      await refresh();
    }
  }
  return {
    rows,
    errors,
    weather,
    mute,
    quiet,
    camera,
    listening,
    hotkey,
    control,
    busyControl,
    notice,
    setNotice,
    notifications,
    mem,
    routines,
    task,
    silent,
    refresh,
  };
}
