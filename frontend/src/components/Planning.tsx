import { Check, ExternalLink } from "lucide-react";
import type { Row } from "../data/console";
// Dates locales au format AAAA-MM-JJ (pas d'UTC : « aujourd'hui » doit rester celui de Romain).
const ymd = (d: Date) => d.toLocaleDateString("sv-SE");
const jourDe = (r: Row) => (r.echeance ?? "").slice(0, 10);
const ecart = (jour: string, aujourdhui: string) =>
  Math.round((Date.parse(jour) - Date.parse(aujourdhui)) / 864e5);
const long = (jour: string) => {
  const s = new Date(jour + "T12:00").toLocaleDateString("fr-FR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  return s.charAt(0).toUpperCase() + s.slice(1);
};
export function echeance(r: Row, now = new Date()) {
  const jour = jourDe(r);
  if (!jour) return null;
  const d = ecart(jour, ymd(now)),
    h = r.heure ? " " + r.heure : "";
  if (d < 0) return { texte: "En retard · " + -d + " j", retard: true };
  if (d === 0) return { texte: "Aujourd’hui" + h, retard: false };
  if (d === 1) return { texte: "Demain" + h, retard: false };
  const court = new Date(jour + "T12:00").toLocaleDateString("fr-FR", {
    day: "numeric",
    month: "short",
  });
  return { texte: court + h, retard: false };
}
/** Ordre de l'accueil : aujourd'hui, puis le retard le plus récent, puis la suite ; les tâches faites en dernier. */
export function prioriser(rows: Row[], now = new Date()) {
  const auj = ymd(now),
    rang = (r: Row) => {
      const j = jourDe(r);
      if (r.done) return 4;
      if (!j) return 3;
      return j === auj ? 0 : j < auj ? 1 : 2;
    };
  return [...rows].sort(
    (a, b) =>
      rang(a) - rang(b) ||
      (rang(a) === 1
        ? jourDe(b).localeCompare(jourDe(a))
        : jourDe(a).localeCompare(jourDe(b))),
  );
}
const couleurs: Record<string, string> = {
  BurstFlow: "amber",
  École: "blue",
  Ironman: "rose",
  Cours: "green",
};
const Tag = ({ t }: { t: string }) => (
  <em className={"tag " + (couleurs[t] ?? "")}>{t}</em>
);
export function TaskItem({
  row,
  onTask,
}: {
  row: Row;
  onTask: (r: Row) => void;
}) {
  const due = row.done ? null : echeance(row);
  return (
    <label className={"task-item " + (row.done ? "done" : "")}>
      <input
        type="checkbox"
        checked={!!row.done}
        onChange={() => onTask(row)}
      />
      <span className="box">{row.done && <Check size={11} />}</span>
      <span className="task-body">
        <span className="task-title">{row.titre}</span>
        <span className="task-meta">
          {row.tags?.map((t) => <Tag key={t} t={t} />)}
          {due && (
            <em className={"due " + (due.retard ? "late" : "")}>{due.texte}</em>
          )}
        </span>
      </span>
    </label>
  );
}
export function MailItem({ row, full }: { row: Row; full?: boolean }) {
  const [urgence, ...autres] = row.tags ?? [];
  return (
    <div className="mail-item">
      <span className="urgence" title={urgence}>
        {urgence?.slice(0, 2)}
      </span>
      <span className="mail-body">
        <strong>{row.titre}</strong>
        <small>
          {row.de}
          {row.de && row.detail ? " · " : ""}
          {row.detail}
        </small>
        <span className="task-meta">
          {autres.map((t) => (
            <Tag key={t} t={t} />
          ))}
          {full && row.lien && (
            <a
              className="mail-link"
              href={row.lien}
              target="_blank"
              rel="noreferrer"
            >
              Ouvrir le mail <ExternalLink size={11} />
            </a>
          )}
        </span>
      </span>
    </div>
  );
}
export function TasksPage({
  rows,
  onTask,
  onPrepare,
  busy,
}: {
  rows: Row[];
  onTask: (r: Row) => void;
  onPrepare: (commande: string) => void;
  busy: boolean;
}) {
  const auj = ymd(new Date()),
    groupes: [string, Row[]][] = [
      ["En retard", rows.filter((r) => !r.done && jourDe(r) && jourDe(r) < auj)],
      ["Aujourd’hui", rows.filter((r) => !r.done && jourDe(r) === auj)],
      ["À venir", rows.filter((r) => !r.done && jourDe(r) > auj)],
      ["Sans échéance", rows.filter((r) => !r.done && !jourDe(r))],
      ["Faites aujourd’hui", rows.filter((r) => r.done)],
    ];
  return (
    <section className="card planning">
      {groupes
        .filter(([, l]) => l.length)
        .map(([nom, l]) => (
          <div className="day" key={nom}>
            <h3>
              {nom} <span>{l.length}</span>
            </h3>
            {l.map((r) => (
              <div className="task-line" key={r.id ?? r.titre}>
                <TaskItem row={r} onTask={onTask} />
                {r.commande && !r.done && (
                  <button
                    className="outline"
                    disabled={busy}
                    onClick={() => onPrepare(r.commande!)}
                  >
                    Préparer
                  </button>
                )}
              </div>
            ))}
          </div>
        ))}
      {!rows.length && <p>Aucune tâche.</p>}
    </section>
  );
}
export function SuiviPage({ rows }: { rows: Row[] }) {
  return (
    <section className="card planning">
      {rows.length ? (
        rows.map((r) => <MailItem key={r.id ?? r.titre} row={r} full />)
      ) : (
        <p>Aucun mail en attente de décision.</p>
      )}
    </section>
  );
}
type Ligne =
  | { genre: "event"; row: Row; ordre: string }
  | { genre: "task"; row: Row; ordre: string };
/** Page Agenda : les événements Google (fixes) et les tâches (déplaçables) jour par jour, avec leurs horaires. */
export function AgendaPage({
  events,
  tasks,
  onTask,
}: {
  events: Row[];
  tasks: Row[];
  onTask: (r: Row) => void;
}) {
  const now = new Date(),
    auj = ymd(now),
    limite = ymd(new Date(now.getTime() + 14 * 864e5)),
    jours = new Map<string, Ligne[]>(),
    ajouter = (jour: string, l: Ligne) =>
      jours.set(jour, [...(jours.get(jour) ?? []), l]);
  jours.set(auj, []); // aujourd'hui s'affiche même sans rien de prévu
  for (const e of events) {
    const heure = /^\d/.test(e.time ?? "") ? e.time! : "";
    ajouter(e.jour ?? auj, { genre: "event", row: e, ordre: heure || "00:00" });
  }
  const retard: Row[] = [],
    sans: Row[] = [],
    plus: Row[] = [];
  for (const t of tasks) {
    const j = jourDe(t);
    if (!j) !t.done && sans.push(t);
    else if (j < auj) !t.done && retard.push(t);
    else if (j > limite) !t.done && plus.push(t);
    else ajouter(j, { genre: "task", row: t, ordre: t.heure || "99:99" });
  }
  const ordre = [...jours.keys()].sort();
  const bloc = (titre: string, l: Row[]) =>
    l.length > 0 && (
      <details className="day">
        <summary>
          {titre} <span>{l.length}</span>
        </summary>
        {l.map((r) => (
          <TaskItem key={r.id ?? r.titre} row={r} onTask={onTask} />
        ))}
      </details>
    );
  return (
    <section className="card planning">
      {bloc("En retard", retard)}
      {ordre.map((j) => {
        const lignes = jours.get(j) ?? [];
        const d = ecart(j, auj);
        return (
          <div className="day" key={j}>
            <h3>
              {d === 0 ? "Aujourd’hui · " : d === 1 ? "Demain · " : ""}
              {long(j)}
            </h3>
            {!lignes.length && <p className="vide">Rien de prévu.</p>}
            {lignes
              .sort((a, b) => a.ordre.localeCompare(b.ordre))
              .map((l) =>
                l.genre === "event" ? (
                  <div className="ev-item" key={"e" + l.row.titre + l.ordre}>
                    <time>
                      {l.ordre === "00:00" && !/^\d/.test(l.row.time ?? "")
                        ? "Journée"
                        : l.row.time + (l.row.fin ? "–" + l.row.fin : "")}
                    </time>
                    <span>{l.row.titre}</span>
                  </div>
                ) : (
                  <div className="ev-item task" key={"t" + (l.row.id ?? l.row.titre)}>
                    <time>{l.row.heure || "à faire"}</time>
                    <TaskItem row={l.row} onTask={onTask} />
                  </div>
                ),
              )}
          </div>
        );
      })}
      {bloc("Plus tard", plus)}
      {bloc("Sans échéance", sans)}
    </section>
  );
}
