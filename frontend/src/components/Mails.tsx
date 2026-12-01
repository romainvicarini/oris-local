import { useEffect, useRef, useState } from "react";
import { Check, ExternalLink, EyeOff, Sparkles } from "lucide-react";
import { api, live, post, type Message, type Row } from "../data/console";

type Pending = { id: number; apercu: string };
type Prepared = { ok: boolean; texte: string; confirmation?: Pending | null };
type Body = { texte: string; raison: string };
const URGENCES: [string, string][] = [
  ["🔴", "Urgent"],
  ["🟠", "Cette semaine"],
  ["⚪", "Quand tu peux"],
];
const jour = (iso?: string) =>
  iso ? iso.slice(8, 10) + "/" + iso.slice(5, 7) : "";
/** Page Mails : à gauche les mails à décider, à droite le mail ouvert et trois façons de décider. */
export function MailsPage({
  rows,
  selected,
  onSelect,
  thread,
  onConfirm,
  working,
  refresh,
  notify,
}: {
  rows: Row[];
  selected?: string;
  onSelect: (id?: string) => void;
  thread: Message[];
  onConfirm: (id: number, yes: boolean) => void;
  working: boolean;
  refresh: () => Promise<void>;
  notify: (m: string) => void;
}) {
  const [body, setBody] = useState<Body | null>(null),
    [reading, setReading] = useState(false),
    [pending, setPending] = useState<Pending | null>(null),
    [outcome, setOutcome] = useState(""),
    [busy, setBusy] = useState(false),
    [replies, setReplies] = useState<Record<string, string>>({}),
    [drafting, setDrafting] = useState(false);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const current = rows.find((r) => r.id === selected),
    open = rows.filter((r) => !r.perime),
    stale = rows.filter((r) => r.perime);
  // Texte de réponse gardé par mail : proposition de départ, puis ce que Romain a modifié.
  const reply = replies[selected ?? ""] ?? current?.proposition ?? "",
    setReply = (t: string) =>
      setReplies((p) => ({ ...p, [selected ?? ""]: t }));
  useEffect(() => {
    if (!selected && rows.length) onSelect((open[0] ?? rows[0]).id);
  }, [selected, rows]);
  useEffect(() => {
    setBody(null);
    setReading(false);
    setPending(null);
  }, [selected]);
  async function prepare(url: string, payload?: unknown) {
    if (!live || busy) return;
    setBusy(true);
    setOutcome("");
    try {
      const r = await api<Prepared>(url, post(payload));
      setPending(r.confirmation ?? null);
      if (!r.confirmation) setOutcome(r.texte);
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function decide(yes: boolean) {
    if (!pending || busy) return;
    setBusy(true);
    try {
      const r = await api<Prepared>(
        "confirmations/" + pending.id + "/" + (yes ? "confirmer" : "refuser"),
        post(),
      );
      setPending(null);
      setOutcome(r.texte);
      if (yes && r.ok) {
        await refresh();
        onSelect(undefined);
      }
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function readBody(id: string) {
    if (!live || body || reading) return;
    setReading(true);
    try {
      const r = await api<Body>("mails/" + id + "/corps");
      if (selectedRef.current === id) setBody(r);
    } catch (e) {
      if (selectedRef.current === id)
        setBody({ texte: "", raison: (e as Error).message });
    } finally {
      setReading(false);
    }
  }
  async function another(id: string) {
    setDrafting(true);
    try {
      const r = await api<{ texte: string }>(
        "mails/" + id + "/proposer",
        post(),
      );
      setReplies((p) => ({ ...p, [id]: r.texte }));
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setDrafting(false);
    }
  }
  const item = (r: Row) => (
    <button
      key={r.id ?? r.titre}
      className={"mail-row " + (r.id === selected ? "on" : "")}
      onClick={() => onSelect(r.id)}
    >
      <span className="mail-from">{r.de || "Expéditeur inconnu"}</span>
      <strong>{r.titre}</strong>
      <small>{r.demande || r.resume}</small>
    </button>
  );
  const proposals: { id: string; libelle: string }[] = !current
    ? []
    : current.type === "À répondre" && current.adresse
      ? [{ id: "repondre", libelle: "Préparer la réponse dans Outlook" }]
      : current.type === "Événement" && current.evenement && !current.perime
        ? [{ id: "agenda", libelle: "Ajouter à l’agenda" }]
        : current.type === "Admin / à faire"
          ? [{ id: "tache", libelle: "Créer une tâche" }]
          : [];
  const feedback = (
    <div role="status">
      {busy ? (
        <p className="small">Traitement en cours…</p>
      ) : outcome ? (
        <p className="mail-outcome">{outcome}</p>
      ) : null}
    </div>
  );
  if (!rows.length)
    return (
      <section className="card">
        <p>Aucun mail en attente de décision.</p>
        {feedback}
      </section>
    );
  return (
    <section className="mails">
      <nav className="mail-list card" aria-label="Mails à décider">
        {URGENCES.map(([pastille, nom]) => {
          const l = open.filter((r) => r.urgence?.startsWith(pastille));
          return (
            l.length > 0 && (
              <div key={nom}>
                <h3>
                  {pastille} {nom} <span>{l.length}</span>
                </h3>
                {l.map(item)}
              </div>
            )
          );
        })}
        {stale.length > 0 && (
          <div>
            <h3>
              Dates dépassées <span>{stale.length}</span>
            </h3>
            {live && (
              <button
                className="outline"
                disabled={busy || working}
                onClick={() => void prepare("mails/perimes")}
              >
                <EyeOff size={13} /> Ignorer ces {stale.length} mails
              </button>
            )}
            {stale.map(item)}
          </div>
        )}
      </nav>
      <article className="mail-detail card">
        {feedback}
        {current ? (
          <>
            <header>
              <h2>{current.titre}</h2>
              <p className="mail-meta">
                {current.de}
                {current.adresse ? " · " + current.adresse : ""}
                {current.boite ? " · " + current.boite : ""}
                {current.time ? " · reçu le " + jour(current.time) : ""}
              </p>
            </header>
            {current.demande && (
              <p className="mail-ask">
                <small>À faire</small>
                {current.demande}
              </p>
            )}
            {current.resume && <p className="mail-summary">{current.resume}</p>}
            {current.evenement && (
              <p className={"mail-date " + (current.perime ? "late" : "")}>
                {current.perime ? "Date dépassée : " : "Date : "}
                {jour(current.evenement)}
                {current.evenement.length > 10
                  ? " à " + current.evenement.slice(11, 16)
                  : ""}
              </p>
            )}
            <div className="mail-actions-line">
              {current.lien && (
                <a
                  className="outline"
                  href={current.lien}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={13} /> Ouvrir le mail
                </a>
              )}
            </div>
            <details
              key={current.id}
              className="mail-full"
              onToggle={(e) => {
                if ((e.target as HTMLDetailsElement).open && current.id)
                  void readBody(current.id);
              }}
            >
              <summary>Message complet</summary>
              {reading && <p className="small">Lecture du message…</p>}
              {body?.texte && <pre>{body.texte}</pre>}
              {body && !body.texte && <p className="small">{body.raison}</p>}
              {!live && (
                <p className="small">Disponible dans ORIS, pas dans l’exemple.</p>
              )}
            </details>
            <div className="mail-decide" role="group" aria-label="Décider">
              <div className="decide-line">
                <button
                  className="outline"
                  disabled={!live || busy || working}
                  onClick={() =>
                    void prepare("mails/" + current.id + "/agir", {
                      action: "fait",
                    })
                  }
                >
                  <Check size={13} /> Déjà traité
                </button>
                <button
                  className="outline"
                  disabled={!live || busy || working}
                  onClick={() =>
                    void prepare("mails/" + current.id + "/agir", {
                      action: "ignorer",
                    })
                  }
                >
                  <EyeOff size={13} /> Rien à faire
                </button>
              </div>
              {proposals.map((p) => (
                <div key={p.id} className="proposal">
                  {p.id === "repondre" && (
                    <>
                      <textarea
                        aria-label="Texte de la réponse"
                        value={reply}
                        rows={5}
                        onChange={(e) => setReply(e.target.value)}
                        placeholder="Texte de la réponse"
                      />
                      <button
                        className="outline"
                        disabled={!live || drafting || busy}
                        onClick={() => current.id && void another(current.id)}
                      >
                        <Sparkles size={13} />{" "}
                        {drafting ? "Rédaction…" : "Autre proposition"}
                      </button>
                    </>
                  )}
                  <button
                    className="primary"
                    disabled={
                      !live ||
                      busy ||
                      working ||
                      (p.id === "repondre" && !reply.trim())
                    }
                    onClick={() =>
                      void prepare("mails/" + current.id + "/agir", {
                        action: p.id,
                        texte: p.id === "repondre" ? reply : "",
                      })
                    }
                  >
                    {p.libelle}
                  </button>
                </div>
              ))}
              <p className="small">
                Ou dis-moi quoi en faire avec la zone en bas : écris ou parle,
                la réponse s’affiche ici.
              </p>
            </div>
            {pending && (
              <div className="mail-confirm" role="alert">
                <pre>{pending.apercu}</pre>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => void decide(true)}
                >
                  Confirmer
                </button>{" "}
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => void decide(false)}
                >
                  Annuler
                </button>
              </div>
            )}
            {thread.map((m, i) => (
              <div
                key={i}
                className={"mail-bubble " + (m.role === "Vous" ? "mine" : "")}
              >
                <small>{m.role}</small>
                <p>{m.text}</p>
                {m.preview && <pre>{m.preview}</pre>}
                {m.confirmation && !m.resolved && (
                  <div>
                    <button
                      className="primary"
                      disabled={working || !m.preview}
                      onClick={() => onConfirm(m.confirmation!, true)}
                    >
                      Confirmer
                    </button>{" "}
                    <button
                      className="outline"
                      disabled={working}
                      onClick={() => onConfirm(m.confirmation!, false)}
                    >
                      Refuser
                    </button>
                  </div>
                )}
              </div>
            ))}
          </>
        ) : (
          <p>Choisis un mail à gauche.</p>
        )}
      </article>
    </section>
  );
}
