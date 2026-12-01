import { useEffect, useRef, useState } from "react";
import {flushSync} from "react-dom";
import {ForecastPanel} from "./components/ForecastPanel";
import {GestureHelp} from "./components/HandTracker";
import {StatusOrb} from "./components/StatusOrb";
import { createRoot } from "react-dom/client";
import { MotionConfig } from "framer-motion";
import {
  ArrowUpRight,
  Network,
  Clock3,
  CalendarDays,
  ArrowLeft,
  Radio,
  X,
  Command,
  MessageCircle,
} from "lucide-react";
import {
  api,
  live,
  post,
  sourceNames,
  type Message,
  type Row,
  type Source,
} from "./data/console";
import { useConsole } from "./hooks/useConsole";
import { TopNav } from "./components/TopNav";
import { ConversationDock } from "./components/ConversationDock";
import { FeedCard, VisionCard, WeatherCard } from "./components/Cards";
import { AgendaPage, TasksPage } from "./components/Planning";
import { MailsPage } from "./components/Mails";
import {
  Core,
  ExecutionPanel,
} from "./pages/Home";
import { ControlCenter } from "./pages/ControlCenter";
import "./style.css";
import { GestureLibrary, MemoryLibrary } from "./components/Libraries";
import { Preferences } from "./components/Preferences";
import { VoiceShortcuts } from "./components/VoiceShortcuts";

declare global { interface Window { orisMedia: {microphone:()=>Promise<MediaStream>;output:(audio:HTMLAudioElement)=>Promise<void>} } }

type Reply = {
  texte: string;
  transcription?: string;
  audio?: string;
  details?: string;
  donnees?: { confirmation?: Confirm };
  confirmation?: Confirm;
};
type Confirm = { id: number; apercu: string };
const moduleNames={...sourceNames,vision:"Vision",meteo:"Météo"};
type HomeModule=keyof typeof moduleNames;
const isModule=(k:string|null):k is HomeModule=>!!k && Object.prototype.hasOwnProperty.call(moduleNames,k);
const center = "Centre de contrôle ORIS";
const pages = [
  "Accueil",
  "Conversation",
  "Automatisations",
  "Mémoire",
  "Apps",
  center,
  "Agenda",
  "Tâches",
  "Mails à traiter",
  "Gmail",
  "WhatsApp",
  "Vision",
  "Voix",
  "Messages",
  "Paramètres",
  "Notifications",
];
function currentPage() {
  try {
    const hash = decodeURIComponent(location.hash.slice(1));
    return pages.includes(hash) ? hash : "Accueil";
  } catch {
    return "Accueil";
  }
}
function go(p: string) {
  location.hash = encodeURIComponent(p);
}
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
function App() {
  const c = useConsole(),
    [page, setPage] = useState(currentPage),
    [pinned,setPinned] = useState<HomeModule|undefined>(() => {
      const k=localStorage.getItem("oris.home.module");
      return isModule(k)?k:undefined;
    }),
    [dragging,setDragging] = useState(false),
    [clock, setClock] = useState(new Date()),
    [text, setText] = useState(""),
    [messages, setMessages] = useState<Message[]>([]),
    [working, setWorking] = useState(false),
    [step, setStep] = useState(0),
    [status, setStatus] = useState(""),
    [recording, setRecording] = useState(false),
    [file, setFile] = useState<File>(),
    [mail, setMail] = useState(""),
    [mailBusy, setMailBusy] = useState(""),
    [openMail, setOpenMail] = useState<string>(),
    [mailMark, setMailMark] = useState(0);
  // Mail ouvert dans la page « Mails à traiter » : la zone de saisie et le micro parlent de ce mail.
  const mailId = (page === sourceNames.suivi || (page==="Accueil" && pinned==="suivi")) ? openMail : undefined;
  const rec = useRef<MediaRecorder | null>(null),
    running = useRef(false),
    openingMic = useRef(false),
    privacy = useRef(true),
    lastMessage = useRef<HTMLDivElement>(null),
    [image, setImage] = useState("");
  privacy.current = c.mute || c.quiet;
  useEffect(() => {
    const change = () => {
      setPage(currentPage());
      c.setNotice("");
      setMail("");
      setMailBusy("");
    };
    window.addEventListener("hashchange", change);
    const timer = setInterval(() => setClock(new Date()), 1000);
    return () => {
      window.removeEventListener("hashchange", change);
      clearInterval(timer);
    };
  }, []);
  useEffect(() => {
    if (page === "Conversation")
      lastMessage.current?.scrollIntoView({ block: "nearest" });
  }, [page, messages]);
  useEffect(() => {
    if (!file?.type.startsWith("image/")) {
      setImage("");
      return;
    }
    const url = URL.createObjectURL(file);
    setImage(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  useEffect(() => {
    if (privacy.current && rec.current?.state === "recording")
      rec.current.stop();
    if (privacy.current) setRecording(false);
  }, [c.mute, c.quiet]);
  const playback = useRef<HTMLAudioElement | null>(null);
  const quietRef = useRef(c.quiet);
  quietRef.current = c.quiet;
  const mailIdRef = useRef<string | undefined>(undefined);
  mailIdRef.current = mailId;
  useEffect(() => {
    if (c.quiet && playback.current) {
      playback.current.pause();
      playback.current = null;
      c.silent.current = !!rec.current;
    }
  }, [c.quiet]);
  const push = (m: Message) => setMessages((p) => [...p, m]);
  function accept(r: Reply) {
    if (r.audio && !quietRef.current) {
      playback.current?.pause();
      const audio = new Audio(r.audio);
      playback.current = audio;
      c.silent.current = true;
      const release = () => {
        if (playback.current === audio) {
          playback.current = null;
          c.silent.current = !!rec.current;
        }
      };
      audio.onended = release;
      audio.onerror = release;
      void window.orisMedia.output(audio).catch(()=>c.setNotice("Sortie choisie indisponible dans le navigateur · lecture sur la sortie par défaut.")).then(()=>{if(playback.current===audio)return audio.play();}).catch(release);
    }
    if (r.transcription) push({ role: "Vous", text: r.transcription });
    const confirm = r.donnees?.confirmation || r.confirmation;
    push({
      role: "ORIS",
      text: r.texte,
      preview: confirm?.apercu || r.details,
      confirmation: confirm?.id,
    });
    setStatus(r.texte);
    if (confirm && !mailId) go("Conversation");
  }
  async function run(job: () => Promise<Reply>, request: string) {
    if (running.current) return;
    running.current = true;
    setWorking(true);
    setStep(live ? 1 : 0);
    setStatus(request + " · Analyse en cours…");
    try {
      if (!live) {
        await pause(720);
        setStep(1);
        setStatus(request + " · Préparation de la réponse…");
        await pause(2200);
      }
      const r = await job();
      setStep(2);
      setStatus(request + " · " + r.texte);
      if (!live) await pause(850);
      accept(r);
    } catch (e) {
      const msg = (e as Error).message;
      push({ role: "ORIS", text: msg });
      setStatus(msg);
    } finally {
      running.current = false;
      setWorking(false);
    }
  }
  const mailRequest = /mail|rappel|brouillon/i.test(
    [...messages].reverse().find((m) => m.role === "Vous")?.text || "",
  );
  function example(t: string): Reply {
    if (/agenda|journée|briefing/i.test(t))
      return {
        texte:
          "Votre journée comprend une revue de projet à 09:30 et un point de conception à 14:00.",
      };
    if (/mail|rappel/i.test(t))
      return {
        texte: "Brouillon préparé dans la session d’exemple.",
        details:
          "Bonjour Clara, je te confirme notre point de conception à 14 h. À tout à l’heure !\nRappel proposé : relire la proposition avant 14 h.",
      };
    if (/météo|temps/i.test(t))
      return {
        texte:
          "À Lille, il fait 8 °C. La température varie de 5 à 11 °C avec un risque de pluie de 20 %.",
      };
    return {
      texte:
        "Demande reçue dans la session d’exemple. Pour obtenir une réponse du modèle local, ouvrez ORIS.cmd.",
    };
  }
  async function send(override?: string) {
    const t = (override ?? text).trim(),
      f = override ? undefined : file;
    if (running.current || recording || (!t && !f)) return;
    let content = t;
    if (f && !f.type.startsWith("image/")) {
      try {
        content = [t, await f.text()].filter(Boolean).join("\n\n");
        if (content.length > 4000)
          throw Error(
            "Le message et le fichier doivent tenir dans 4 000 caractères.",
          );
      } catch (e) {
        c.setNotice((e as Error).message);
        return;
      }
    }
    if (running.current) return;
    const picture = f?.type.startsWith("image/")
      ? URL.createObjectURL(f)
      : undefined;
    push({ role: "Vous", text: t || f!.name, attachment: f?.name, picture });
    setText("");
    setFile(undefined);
    if (picture && f) {
      const data = new FormData();
      data.append("image",f);
      data.append("question",t);
      go("Conversation");
      await run(() => live ? api<Reply>("chat/image",{method:"POST",body:data})
        : Promise.resolve({texte:"L’analyse des photos est disponible dans ORIS local."}),"Lecture de la photo");
      return;
    }
    await run(
      () =>
        live
          ? api<Reply>(
              "chat",
              post({ texte: content, voix: false, mail: mailId ?? "" }),
            )
          : Promise.resolve(
              f
                ? {
                    texte:
                      "Pièce jointe reçue dans la session d’exemple : " +
                      f.name,
                  }
                : example(t),
            ),
      t || f!.name,
    );
  }
  async function speak() {
    if (privacy.current || running.current || openingMic.current) return;
    if (!live) {
      if (recording) setText("Prépare un brouillon pour Clara et un rappel.");
      setRecording(!recording);
      return;
    }
    if (rec.current?.state === "recording") {
      rec.current.stop();
      return;
    }
    playback.current?.pause();
    playback.current = null;
    c.silent.current = false;
    const selectedMail = mailIdRef.current;
    openingMic.current = true;
    try {
      const stream = await window.orisMedia.microphone();
      if (privacy.current || running.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      let recorder: MediaRecorder;
      try {
        recorder = new MediaRecorder(stream);
      } catch (e) {
        stream.getTracks().forEach((t) => t.stop());
        throw e;
      }
      rec.current = recorder;
      const parts: Blob[] = [];
      recorder.ondataavailable = (e) => parts.push(e.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        c.silent.current = false;
        setRecording(false);
        rec.current = null;
        if (privacy.current) return;
        const data = new FormData();
        data.append(
          "audio",
          new Blob(parts, { type: recorder.mimeType }),
          "voix.webm",
        );
        void run(
          () =>
            api<Reply>(
              "voice?voix=" +
                !quietRef.current +
                (selectedMail ? "&mail=" + encodeURIComponent(selectedMail) : ""),
              { method: "POST", body: data },
            ),
          "Transcription de la dictée",
        );
      };
      recorder.start();
      c.silent.current = true;
      setRecording(true);
    } catch {
      c.setNotice("Micro indisponible. Vérifiez l’autorisation du navigateur.");
    } finally {
      openingMic.current = false;
    }
  }
  async function confirm(id: number, yes: boolean) {
    if (running.current) return;
    running.current = true;
    setWorking(true);
    setStatus(yes ? "Confirmation en cours…" : "Refus en cours…");
    try {
      const r = await api<Reply>(
        "confirmations/" + id + "/" + (yes ? "confirmer" : "refuser"),
        post(),
      );
      setMessages((p) =>
        p.map((m) => (m.confirmation === id ? { ...m, resolved: true } : m)),
      );
      accept(r);
      void c.refresh();
    } catch (e) {
      setStatus("");
      c.setNotice((e as Error).message);
    } finally {
      running.current = false;
      setWorking(false);
    }
  }
  const listening = !c.quiet && !c.mute && (recording || c.listening);
  const date = clock.toLocaleDateString("fr-FR", {
      weekday: "long",
      day: "numeric",
      month: "long",
    }),
    time = clock.toLocaleTimeString("fr-FR", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  function pin(k?:HomeModule){
    const update=()=>flushSync(()=>setPinned(k));
    if(document.startViewTransition && !window.matchMedia("(prefers-reduced-motion: reduce)").matches)
      document.startViewTransition(update);
    else update();
    if(k)localStorage.setItem("oris.home.module",k);
    else localStorage.removeItem("oris.home.module");
  }
  function slot(k:HomeModule, content:React.ReactNode){
    const displaced=pinned===k;
    return <div key={k} style={{viewTransitionName:"home-"+(displaced?"core":k)}} draggable
      onDragStart={e=>{e.dataTransfer.setData("application/x-oris-module",displaced?"core":k);e.dataTransfer.effectAllowed="move";setDragging(true);}}
      onDragEnd={()=>setDragging(false)}>
      {displaced?<button className="card small-core" onClick={()=>pin()} aria-label="Remettre le noyau au centre">
        <StatusOrb mode={working?"executing":listening?"listening":"idle"}/><strong>Noyau ORIS</strong></button>:content}
    </div>;
  }
  function card(k: Source) {
    const today = clock.toLocaleDateString("fr-FR", {
      day: "2-digit",
      month: "2-digit",
    });
    return (
      <FeedCard
        key={k}
        source={k}
        demo={!live}
        rows={
          k === "agenda" && live
            ? c.rows[k].filter((r) => r.detail.startsWith(today))
            : c.rows[k]
        }
        error={c.errors[k]}
        working={
          !live && working && (mailRequest ? k !== "whatsapp" : k === "agenda")
        }
        onOpen={() => page==="Accueil"?pin(k):go(sourceNames[k])}
        onTask={c.task}
      />
    );
  }
  const vision = (
    <VisionCard active={c.camera} toggle={() => void c.control("camera")} />
  );
  const activeSource = (Object.keys(sourceNames) as Source[]).find(
    (k) => sourceNames[k] === page,
  );
  function preparerTache(commande: string) {
    go("Conversation");
    if (commande.endsWith("avec ")) {
      setText(commande);
      document.querySelector<HTMLInputElement>(".dock form input")?.focus();
    } else {
      void send(commande);
    }
  }
  const mailRequestId = useRef(0);
  function list(rows: Row[], error?: string, source=activeSource) {
    return (
      <section className="card reader">
        {error ? (
          <p role="status">{error}</p>
        ) : rows.length ? (
          rows.map((r, i) => (
            <article key={i}>
              {r.time && <time>{r.time}</time>}
              <div>
                <h3>{r.titre}</h3>
                <p>{r.detail}</p>
                {source === "taches" && r.commande && (
                  <button
                    className="outline"
                    disabled={working || recording}
                    onClick={() => preparerTache(r.commande!)}
                  >
                    Préparer
                  </button>
                )}
                {source === "mails" && r.id && (
                  <button
                    className="link"
                    onClick={async () => {
                      const id = r.id!;
                      const request = ++mailRequestId.current;
                      setMailBusy(id);
                      setMail("");
                      try {
                        const body = await api<{ texte: string }>(
                          "messages/gmail/" + encodeURIComponent(id),
                        );
                        if (request === mailRequestId.current)
                          setMail(body.texte);
                      } catch (e) {
                        if (request === mailRequestId.current)
                          setMail((e as Error).message);
                      }
                    }}
                  >
                    Lire le message
                  </button>
                )}
                {mailBusy === r.id && r.id && <p>{mail || "Chargement…"}</p>}
              </div>
            </article>
          ))
        ) : (
          <p>Aucun élément à afficher.</p>
        )}
      </section>
    );
  }
  function sourceView(activeSource:Source){
    return activeSource === "agenda" && !c.errors.agenda ? (
          <AgendaPage
            events={c.rows.agenda}
            tasks={c.rows.taches}
            onTask={c.task}
          />
        ) : activeSource === "taches" && !c.errors.taches ? (
          <TasksPage
            rows={c.rows.taches}
            onTask={c.task}
            onPrepare={preparerTache}
            busy={working || recording}
          />
        ) : activeSource === "suivi" && !c.errors.suivi ? (
          <MailsPage
            rows={c.rows.suivi}
            selected={openMail}
            onSelect={(id) => {
              setOpenMail(id);
              setMailMark(messages.length);
            }}
            thread={messages.slice(mailMark)}
            onConfirm={(id, yes) => void confirm(id, yes)}
            working={working}
            refresh={c.refresh}
            notify={c.setNotice}
          />
        ) : activeSource ? (
          list(c.rows[activeSource], c.errors[activeSource],activeSource)
        ) : null;
  }
  return (
    <MotionConfig reducedMotion="user">
      <TopNav
        page={page === center ? "Apps" : page}
        go={go}
        mute={c.mute}
        quiet={c.quiet}
        camera={c.camera}
        act={c.control}
      />
      <main>
        <div className="page-head">
          <div>

            <h1>{page === "Accueil" ? "Vue d’ensemble" : page}</h1>
          </div>
          <div className="head-side">
            <span className="date">
              <CalendarDays size={14} />
              {date}
              <b>{time}</b>
            </span>
            {page !== center && (
              <button className="outline" onClick={() => go(center)}>
                <Network size={15} />
                Centre de contrôle
                <ArrowUpRight size={13} />
              </button>
            )}
            {page === center && (
              <button className="outline" onClick={() => go("Accueil")}>
                <ArrowLeft size={14} />
                Accueil
              </button>
            )}
          </div>
        </div>
        {c.notice && (
          <div className="notice" role="alert">
            {c.notice}
            <button aria-label="Fermer" onClick={() => c.setNotice("")}>
              <X size={15} />
            </button>
          </div>
        )}
        {page === "Accueil" ? (
          <div className="dashboard">
            <aside className="left">
              {slot("vision",<VisionCard active={c.camera} toggle={()=>void c.control("camera")} onOpen={()=>pin("vision")}/>)}
              {slot("meteo",<WeatherCard weather={c.weather} error={c.errors.weather} onOpen={()=>pin("meteo")}/>)}
            </aside>
            <div style={{viewTransitionName:"home-"+(pinned??"core")}} className={"middle home-center"+(dragging?" drop-ready":"")} onDragOver={e=>{if(e.dataTransfer.types.includes("application/x-oris-module"))e.preventDefault();}}
              onDrop={e=>{e.preventDefault();setDragging(false);const k=e.dataTransfer.getData("application/x-oris-module");if(isModule(k))pin(k);else if(k==="core")pin();}}>
              {dragging&&<div className="drop-hint">Déposer le module ici</div>}
              {pinned?<section className="pinned-module"><header><h2>{moduleNames[pinned]}</h2>
                {pinned!=="meteo"&&<button className="outline" onClick={()=>go(moduleNames[pinned])}>Pleine page</button>}
                <button className="outline" onClick={()=>pin()}>Revenir au noyau</button></header>
                {pinned==="meteo"?<ForecastPanel/>:pinned==="vision"?<div className="expanded-vision">{vision}<GestureHelp/><details><summary>Créer ou modifier mes signes</summary><GestureLibrary camera={c.camera}/></details></div>:sourceView(pinned)}</section>:<Core mode={working?"executing":listening?"listening":"idle"} go={go}/>}
            </div>
            <aside className="right">
              {working && (
                <ExecutionPanel step={step} demo={!live && mailRequest} />
              )}{" "}
              {(["agenda", "taches", "suivi", "mails", "whatsapp"] as Source[]).map(k=>slot(k,card(k)))}
            </aside>
          </div>
        ) : page === center || page === "Apps" ? (
          <ControlCenter go={go} />
        ) : page === "Conversation" ? (
          <section className="card history">
            {!messages.length ? (
              <div className="empty">
                <MessageCircle />
                <h2>Nouvelle conversation</h2>
                <p>Commencez par une question ou demandez votre briefing.</p>
                <button
                  className="outline"
                  onClick={() => send("Fais-moi un briefing de ma journée")}
                >
                  Demander mon briefing
                </button>
              </div>
            ) : (
              messages.map((m, i) => (
                <article
                  className={"bubble " + (m.role === "Vous" ? "mine" : "")}
                  key={i}
                >
                  <small>{m.role}</small>
                  <p>{m.text}</p>
                  {m.attachment && <small>{m.attachment}</small>}
                  {m.picture && (
                    <img
                      className="attachment-preview"
                      src={m.picture}
                      alt={m.attachment}
                    />
                  )}
                  {m.preview && <pre>{m.preview}</pre>}
                  {m.confirmation && !m.resolved && (
                    <div>
                      <button
                        className="primary"
                        disabled={working || !m.preview}
                        onClick={() => confirm(m.confirmation!, true)}
                      >
                        Confirmer
                      </button>{" "}
                      <button
                        className="outline"
                        disabled={working}
                        onClick={() => confirm(m.confirmation!, false)}
                      >
                        Refuser
                      </button>
                    </div>
                  )}
                </article>
              ))
            )}
            <div ref={lastMessage} />
          </section>
        ) : page === "Voix" ? <VoiceShortcuts/> : page === "Vision" ? (
          <div className="gesture-page"><div>{vision}<GestureHelp/></div><GestureLibrary camera={c.camera}/></div>
        ) : activeSource ? (
          sourceView(activeSource)
        ) : page === "Mémoire" ? (
          <MemoryLibrary/>
        ) : page === "Automatisations" ? (
          list(c.routines, c.errors.routines)
        ) : page === "Messages" ? (
          <div className="pair">
            {card("mails")}
            {card("whatsapp")}
          </div>
        ) : page === "Notifications" ? (
          list(
            c.notifications.map((titre) => ({ titre, detail: "" })),
            c.errors.notifications,
          )
        ) : (
          <Preferences controls={[["micro","Microphone",!c.mute],["discret","Mode discret",c.quiet],["camera","Caméra et gestes",c.camera],["raccourci","Raccourci clavier pour parler",c.hotkey]]} busy={c.busyControl} toggle={c.control}/>
        )}
        {image && (
          <img
            className="attachment-preview"
            src={image}
            alt="Aperçu de la pièce jointe"
          />
        )}
        <ConversationDock
          text={text}
          setText={setText}
          send={() => send()}
          speak={speak}
          recording={recording}
          blocked={c.mute || c.quiet}
          busy={working}
          last={
            recording
              ? live
                ? "Dictée en cours…"
                : "Dictée d’exemple en cours…"
              : status
          }
          file={file?.name || ""}
          clear={() => setFile(undefined)}
          notify={c.setNotice}
          attach={(f) => {
            if (f.type.startsWith("image/") && f.size > 12*1024*1024) {
              c.setNotice("Photo trop volumineuse (12 Mo maximum).");
              return;
            }
            if (
              !f.type.startsWith("image/") &&
              (!/\.(txt|md)$/i.test(f.name) || f.size > 16000)
            ) {
              c.setNotice(
                "Choisissez un fichier texte de 4 000 caractères maximum.",
              );
              return;
            }
            setFile(f);
          }}
        >
          {page === "Accueil" && (
            <div className="shortcuts">
              <span>
                <Command size={13} />
                Accès rapide
              </span>
              <button
                disabled={working}
                onClick={() => send("Fais-moi un briefing de ma journée")}
              >
                Mon briefing <ArrowUpRight />
              </button>
              <button
                disabled={working}
                onClick={() => {
                  setText("Prépare un mail pour ");
                  document
                    .querySelector<HTMLInputElement>(".dock form input")
                    ?.focus();
                }}
              >
                Préparer un mail <ArrowUpRight />
              </button>
            </div>
          )}
        </ConversationDock>
        <div className="bottom">
          <span>
            <i />
            {live ? "ORIS local" : "Données d’exemple"}
          </span>
          <span>
            <Clock3 size={11} />
            Heure locale
          </span>
        </div>
      </main>
    </MotionConfig>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
