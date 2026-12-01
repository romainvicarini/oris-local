import {
  Hexagon,
  House,
  MessagesSquare,
  Workflow,
  Layers3,
  LayoutGrid,
  Mic,
  MicOff,
  ScanEye,
  Bell,
  Settings,
  Moon,
  type LucideIcon,
} from "lucide-react";
export const navItems: [string, LucideIcon][] = [
  ["Accueil", House],
  ["Conversation", MessagesSquare],
  ["Automatisations", Workflow],
  ["Mémoire", Layers3],
  ["Apps", LayoutGrid],
];
export function IconButton({
  icon: Icon,
  label,
  onClick,
  active,
  disabled,
}: {
  icon: LucideIcon;
  label: string;
  onClick: () => void;
  active?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      className={"icon-button " + (active ? "selected" : "")}
      title={label}
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
      disabled={disabled}
    >
      <Icon size={18} />
    </button>
  );
}
export function Brand() {
  return (
    <span className="brand">
      <span className="mark">
        <Hexagon />
        <i />
      </span>
      ORIS
    </span>
  );
}
export function TopNav({
  page,
  go,
  mute,
  quiet,
  camera,
  act,
}: {
  page: string;
  go: (p: string) => void;
  mute: boolean;
  quiet: boolean;
  camera: boolean;
  act: (k: string) => void;
}) {
  return (
    <header className="top">
      <button aria-label="Accueil ORIS" onClick={() => go("Accueil")}>
        <Brand />
      </button>
      <nav>
        {navItems.map(([name, I]) => (
          <button
            aria-current={page === name ? "page" : undefined}
            key={name}
            onClick={() => go(name)}
          >
            <I size={16} />
            {name}
          </button>
        ))}
      </nav>
      <div className="controls">
        <IconButton
          icon={mute ? MicOff : Mic}
          label={mute ? "Activer le micro" : "Couper le micro"}
          active={!mute}
          onClick={() => act("micro")}
        />
        <IconButton
          icon={Moon}
          label="Mode discret"
          active={quiet}
          onClick={() => act("discret")}
        />
        <IconButton
          icon={ScanEye}
          label="Vision par caméra"
          active={camera}
          onClick={() => act("camera")}
        />
        <i />
        <IconButton
          icon={Bell}
          label="Notifications"
          onClick={() => go("Notifications")}
        />
        <IconButton
          icon={Settings}
          label="Paramètres"
          onClick={() => go("Paramètres")}
        />
      </div>
    </header>
  );
}
