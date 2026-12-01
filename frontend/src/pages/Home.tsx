import {
  Orbit,
  Activity,
  Check,
  LoaderCircle,
  Clock3,
} from "lucide-react";
import { StatusOrb } from "../components/StatusOrb";
import { type Mode, states } from "../data/console";
export function ExecutionPanel({
  step,
  demo,
}: {
  step: number;
  demo: boolean;
}) {
  const desc = demo
    ? [
        "Compréhension du contexte",
        "Préparation du brouillon et du rappel",
        "Préparation de la réponse finale",
      ]
    : [
        "Demande reçue",
        "Traitement par l’assistant local",
        "Réponse disponible",
      ];
  return (
    <section className="card execution">
      <header>
        <Activity size={17} />
        <h2>Ce qu’ORIS fait</h2>
      </header>
      {[
        "Analyse de votre demande",
        "Exécution des actions",
        "Finalisation et réponse",
      ].map((s, i) => {
        const I = i < step ? Check : i === step ? LoaderCircle : Clock3;
        return (
          <div
            key={s}
            className={
              "step s" + (i < step ? "done" : i === step ? "now" : "next")
            }
          >
            <I size={15} />
            <span>
              <strong>{s}</strong>
              <small>{desc[i]}</small>
            </span>
          </div>
        );
      })}
    </section>
  );
}
export function Core({mode,go}:{mode:Mode;go:(page:string)=>void}){
  const labels=[["Gestes de la main","Vision"],["Mémoire","Mémoire"],["Raccourcis vocaux","Voix"],["Paramètres","Paramètres"]];
  return (
    <section className={"core " + mode}>
      <header>
        <Orbit size={17} />
        <h2>Noyau ORIS</h2>
        <span className="core-ind">
          <i />{" "}
          {mode === "idle"
            ? "EN VEILLE"
            : mode === "listening"
              ? "ÉCOUTE"
              : "ACTIF"}
        </span>
      </header>
      <div className="field">
        <div className="crosshair" />
        <StatusOrb mode={mode} />
        {labels.map(([s,page], i) => (
          <button key={page} className={"callout c" + i} onClick={()=>go(page)}>
            <i />
            {s}
          </button>
        ))}
      </div>
      <div className="state">
        <div className="wave" aria-hidden>
          {Array.from({ length: 27 }, (_, i) => (
            <i
              key={i}
              style={{
                height:
                  3 +
                  Math.abs(Math.sin(i * 1.94)) *
                    14 *
                    Math.sin((Math.PI * i) / 27) +
                  "px",
                animationDelay: i * -0.09 + "s",
              }}
            />
          ))}
        </div>
        <h2>{states[mode][0]}</h2>
        <p>{states[mode][1]}</p>
      </div>
    </section>
  );
}
