import { useId, type ReactNode } from "react";
import {
  Aperture,
  ArrowUpRight,
  CalendarDays,
  CheckSquare,
  Inbox,
  CloudSun,
  CloudRain,
  Cloud,
  Sun,
  MapPin,
  Droplets,
  Wind,
  Mail,
  MessageCircle,
  ScanEye,
  Video,
  VideoOff,
  type LucideIcon,
} from "lucide-react";
import {
  live,
  sourceNames,
  type Source,
  type Row,
  type Weather,
} from "../data/console";
import { HandTracker } from "./HandTracker";
import { MailItem, TaskItem, prioriser } from "./Planning";
export function InfoCard({
  title,
  icon: Icon,
  action,
  children,
  tone = "cyan",
  onOpen,
}: {
  title: string;
  icon: LucideIcon;
  action?: ReactNode;
  children: ReactNode;
  tone?: string;
  onOpen?: () => void;
}) {
  return (
    <section className={"card " + tone}>
      <header>
        <span className="card-icon">
          <Icon size={17} />
        </span>
        <h2>{onOpen ? <button onClick={onOpen}>{title}</button> : title}</h2>
        {action}
        {onOpen && (
          <button
            className="jump"
            aria-label={"Ouvrir " + title}
            onClick={onOpen}
          >
            <ArrowUpRight size={15} />
          </button>
        )}
      </header>
      {children}
    </section>
  );
}
export function VisionCard({
  active,
  toggle, onOpen,
}: {
  active: boolean;
  toggle: () => void;
  onOpen?: () => void;
}) {
  return (
    <InfoCard
      title="Vision" onOpen={onOpen}
      icon={ScanEye}
      action={
        <span className={"pill " + (active ? "green" : "")}>
          {active ? "Active" : "En veille"}
        </span>
      }
    >
      {active && live ? (
        <HandTracker active />
      ) : (
        <div className={"lens-stage " + (active ? "online" : "")}>
          <div className="lens">
            <Aperture strokeWidth={1} size={50} />
          </div>
        </div>
      )}
      <button className="camera-button" onClick={toggle}>
        {active ? <VideoOff size={15} /> : <Video size={15} />}{" "}
        {active ? "Désactiver" : "Activer"} la caméra
      </button>
    </InfoCard>
  );
}
export function WeatherCard({
  weather,
  error, onOpen,
}: {
  weather?: Weather;
  onOpen?:()=>void;
  error?: string;
}) {
  const id = useId(),
    w = weather,
    Icon =
      w && /pluie|averse|bruine/.test(w.ciel)
        ? CloudRain
        : w && /couvert|brouillard/.test(w.ciel)
          ? Cloud
          : w && w.ciel === "ciel dégagé"
            ? Sun
            : CloudSun;
  return (
    <InfoCard onOpen={onOpen} title="Météo" icon={CloudSun} tone="gold">
      {w && !error ? (
        <>
          <div className="weather-place">
            <MapPin size={13} />
            {w.ville}
          </div>
          <div className="weather-now">
            <span>
              {w.temperature}
              <sup>°C</sup>
            </span>
            <svg width="68" height="54" viewBox="0 0 72 62" aria-hidden>
              <defs>
                <linearGradient id={id} x2=".6" y2="1">
                  <stop stopColor="#ffd886" />
                  <stop offset=".5" stopColor="#a4cad9" />
                  <stop offset="1" stopColor="#547c9b" />
                </linearGradient>
              </defs>
              <Icon
                x="4"
                y="1"
                width="62"
                height="58"
                stroke={"url(#" + id + ")"}
                strokeWidth={1.4}
              />
            </svg>
          </div>
          <strong className="conditions">{w.ciel}</strong>
          <p className="small">
            Aujourd’hui, de {w.min}° à {w.max}°.
          </p>
          <div className="weather-stats">
            <span>
              <Droplets />
              Pluie <b>{w.pluie ?? "—"} %</b>
            </span>
            <span>
              <Wind />
              Vent max. <b>{w.vent ?? "—"} km/h</b>
            </span>
          </div>
        </>
      ) : (
        <p className="small">{error || "Chargement…"}</p>
      )}
    </InfoCard>
  );
}
export type FeedProps = {
  source: Source;
  rows: Row[];
  error?: string;
  demo: boolean;
  onOpen: () => void;
  onTask: (row: Row) => void;
  working?: boolean;
};
const icons = {
  agenda: CalendarDays,
  taches: CheckSquare,
  suivi: Inbox,
  mails: Mail,
  whatsapp: MessageCircle,
};
export function FeedCard({
  source,
  rows,
  error,
  demo,
  onOpen,
  onTask,
  working,
}: FeedProps) {
  const count = rows.filter((r) => r.done).length,
    tasks = source === "taches",
    suivi = source === "suivi",
    feed = source === "mails" || source === "whatsapp";
  if (tasks) rows = prioriser(rows);
  return (
    <InfoCard
      title={sourceNames[source]}
      icon={icons[source]}
      tone={
        {
          agenda: "blue",
          taches: "cyan",
          suivi: "rose",
          mails: "rose",
          whatsapp: "green",
        }[source]
      }
      onOpen={onOpen}
      action={
        <span className="count">
          {working
            ? "En cours"
            : tasks
              ? count + " sur " + rows.length
              : suivi
                ? rows.length + " à traiter"
                : feed && demo
                ? rows.length + " nouveau" + (rows.length > 1 ? "x" : "")
                : source === "agenda"
                  ? "Aujourd’hui"
                  : ""}
        </span>
      }
    >
      {error || !rows.length ? (
        <p className="small">{error || "Aucun élément."}</p>
      ) : (
        <>
          {rows.slice(0, tasks ? 4 : suivi ? 2 : feed ? 1 : 2).map((r, i) =>
            tasks ? (
              <TaskItem key={r.id ?? r.titre} row={r} onTask={onTask} />
            ) : suivi ? (
              <button className="mail-open" key={r.id ?? i} onClick={onOpen}>
                <MailItem row={r} />
              </button>
            ) : (
              <button
                className={"record " + (feed ? "feed" : "")}
                key={i}
                onClick={onOpen}
              >
                {!feed && <time>{r.time}</time>}
                <span>
                  <strong>{r.titre}</strong>
                  <small>{r.detail}</small>
                </span>
                {feed && <time>{r.time}</time>}
              </button>
            ),
          )}
          {tasks && (
            <div className="progress">
              <i style={{ width: (100 * count) / rows.length + "%" }} />
            </div>
          )}
        </>
      )}
    </InfoCard>
  );
}
