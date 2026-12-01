import { useState } from "react";
import {
  House,
  MessagesSquare,
  CalendarDays,
  Mail,
  Workflow,
  Database,
  ScanEye,
  Settings,
  ArrowUpRight,
  Network,
  type LucideIcon,
} from "lucide-react";
import { StatusOrb } from "../components/StatusOrb";
const nodes: [string, LucideIcon, string, string][] = [
  [
    "Accueil",
    House,
    "Le tableau de bord personnel réunit vos outils autour du noyau ORIS.",
    "Consulter la journée et interroger ORIS.",
  ],
  [
    "Conversation",
    MessagesSquare,
    "Le fil de vos échanges écrits et vocaux avec l’assistant.",
    "Relire une réponse et poursuivre une demande.",
  ],
  [
    "Agenda",
    CalendarDays,
    "Les rendez-vous de votre calendrier.",
    "Consulter les horaires et les détails.",
  ],
  [
    "Messages",
    Mail,
    "Les aperçus de Gmail et de WhatsApp.",
    "Parcourir les échanges récents.",
  ],
  [
    "Automatisations",
    Workflow,
    "Les rappels et les actions planifiées.",
    "Suivre les prochaines échéances.",
  ],
  [
    "Mémoire",
    Database,
    "Les informations que vous avez demandé à ORIS de retenir.",
    "Consulter les souvenirs enregistrés.",
  ],
  [
    "Vision",
    ScanEye,
    "Le module local de reconnaissance des gestes.",
    "Activer ou suspendre la caméra.",
  ],
  [
    "Paramètres",
    Settings,
    "Les préférences de la console et des entrées vocales.",
    "Régler le micro et le mode discret.",
  ],
];
export function ModuleNode({
  index,
  selected,
  choose,
}: {
  index: number;
  selected: boolean;
  choose: () => void;
}) {
  const [name, I] = nodes[index];
  return (
    <button
      className={"module-node " + (selected ? "chosen" : "")}
      aria-pressed={selected}
      onClick={choose}
    >
      <I size={19} />
      {name}
    </button>
  );
}
export function ControlCenter({ go }: { go: (s: string) => void }) {
  const [idx, select] = useState(1),
    [name, I, desc, actions] = nodes[idx];
  return (
    <div className="architecture">
      <div className="network">
        <svg
          className="wires"
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          aria-hidden
        >
          {nodes.map((_, i) => (
            <path
              key={i}
              d={
                "M50 50 L" +
                (i < 4 ? "32" : "68") +
                " " +
                (12.5 + (i % 4) * 25) +
                " H" +
                (i < 4 ? "18" : "82")
              }
              className={i === idx ? "chosen" : ""}
            />
          ))}
        </svg>
        <div className="network-orb">
          <StatusOrb mode="idle" />
        </div>
        {nodes.map(([s], i) => (
          <div className={"node-slot n" + i} key={s}>
            <ModuleNode
              index={i}
              selected={idx === i}
              choose={() => select(i)}
            />
          </div>
        ))}
      </div>
      <section className="card module-details">
        <span className="big-icon">
          <I />
        </span>
        <p className="kicker">
          <Network size={13} />
          Module ORIS
        </p>
        <h2>{name}</h2>
        <p>{desc}</p>
        <hr />
        <h3>Fonction</h3>
        <p>{actions}</p>
        <button className="primary" onClick={() => go(name)}>
          Ouvrir <ArrowUpRight size={15} />
        </button>
      </section>
    </div>
  );
}
