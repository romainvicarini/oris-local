import { useEffect, useRef, type ReactNode } from "react";
import {
  Mic,
  MicOff,
  Square,
  ArrowUp,
  Paperclip,
  ImagePlus,
  X,
  AudioLines,
} from "lucide-react";
import { IconButton } from "./TopNav";
export function ConversationDock({
  text,
  setText,
  send,
  speak,
  recording,
  blocked,
  busy,
  last,
  attach,
  notify,
  file,
  clear,
  children,
}: {
  children?: ReactNode;
  text: string;
  setText: (t: string) => void;
  send: () => void;
  speak: () => void;
  recording: boolean;
  blocked: boolean;
  busy: boolean;
  last: string;
  notify: (message:string)=>void;
  attach: (f: File) => void;
  file: string;
  clear: () => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  useEffect(() => {
    function paste(event: ClipboardEvent) {
      const photo=Array.from(event.clipboardData?.items ?? []).find(i=>i.kind==="file" && i.type.startsWith("image/"))?.getAsFile();
      if (photo) {event.preventDefault();attach(photo);}
    }
    async function shortcut(event: KeyboardEvent) {
      if (!event.altKey || event.ctrlKey || event.metaKey || event.code!=="KeyV" || event.repeat) return;
      event.preventDefault();
      try {
        for(const item of await navigator.clipboard.read()) {
          const type=item.types.find(t=>t.startsWith("image/"));
          if(!type)continue;
          const blob=await item.getType(type);
          attach(new File([blob],"Photo collée."+type.split("/")[1],{type}));
          return;
        }
        notify("Aucune photo dans le presse-papiers.");
      } catch {notify("Clique dans le message puis utilise Ctrl + V pour coller la photo.");}
    }
    window.addEventListener("paste",paste);
    window.addEventListener("keydown",shortcut);
    return ()=>{window.removeEventListener("paste",paste);window.removeEventListener("keydown",shortcut);};
  },[attach,notify]);
  function pick(accept: string) {
    if (picker.current) {
      picker.current.accept = accept;
      picker.current.click();
    }
  }
  return (
    <footer className="dock">
      {children}
      <div role="status">
        {last && (
          <div className="dock-status">
            <AudioLines size={14} aria-hidden />
            <span>{last}</span>
          </div>
        )}
      </div>
      {file && (
        <div className="file-chip">
          {file}
          <IconButton
            icon={X}
            label="Retirer la pièce jointe"
            onClick={clear}
          />
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <button
          type="button"
          className={"talk " + (recording ? "hot" : "")}
          disabled={busy || blocked}
          title={
            blocked
              ? "Activez le micro dans la barre du haut"
              : recording
                ? "Terminer la dictée"
                : "Commencer la dictée"
          }
          aria-label={recording ? "Terminer la dictée" : "Commencer la dictée"}
          onClick={speak}
        >
          {recording ? (
            <Square size={17} />
          ) : blocked ? (
            <MicOff size={20} />
          ) : (
            <Mic size={21} />
          )}
        </button>
        <input
          aria-label="Message à ORIS"
          maxLength={4000}
          placeholder={
            recording ? "Dictée en cours…" : "Écris ou parle à ORIS…"
          }
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button
          type="button"
          className="accessory"
          title="Joindre un texte"
          onClick={() => pick(".txt,.md,text/plain")}
        >
          <Paperclip size={18} />
        </button>
        <button
          type="button"
          className="accessory"
          title="Joindre une image (coller avec Alt + V ou Ctrl + V)"
          onClick={() => pick("image/png,image/jpeg,image/webp,image/gif,image/bmp")}
        >
          <ImagePlus size={18} />
        </button>
        <button
          className="send"
          title="Envoyer"
          aria-label="Envoyer"
          disabled={busy || recording || (!text.trim() && !file)}
        >
          <ArrowUp size={20} />
        </button>
      </form>
      <input
        type="file"
        hidden
        ref={picker}
        onChange={(e) => {
          if (e.target.files?.[0]) attach(e.target.files[0]);
          e.target.value = "";
        }}
      />
    </footer>
  );
}
