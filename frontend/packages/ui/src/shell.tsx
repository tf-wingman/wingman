import { useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { Cable, Settings2, UserRound } from "lucide-react";
import { useConnection } from "./api";

export const themes = [
  ["material-light", "Material Light"],
  ["material-dark", "Material Dark"],
  ["monokai-light", "Monokai Extended Light"],
  ["monokai-dark", "Monokai Extended Dark"],
  ["solarized-light", "Solarized Light"],
  ["solarized-dark", "Solarized Dark"],
];

export function ConnectionForm({ disabled = false }: { disabled?: boolean }) {
  const connection = useConnection();
  const [draft, setDraft] = useState(connection.endpoint);
  return (
    <form
      className="connection-form"
      onSubmit={(event) => {
        event.preventDefault();
        connection.connect(draft);
      }}
    >
      <label>
        API URL
        <input
          required
          disabled={disabled}
          type="url"
          value={draft}
          placeholder="https://host/api/v1"
          onChange={(event) => setDraft(event.target.value)}
        />
      </label>
      <button type="submit" disabled={disabled || connection.connecting}>
        {connection.connecting ? "Connecting…" : "Connect"}
      </button>
      {connection.error && (
        <p className="error" role="alert">
          {connection.error.message}
        </p>
      )}
    </form>
  );
}

export function ThemePicker() {
  const { preferences } = useConnection();
  const [theme, setTheme] = useState(
    document.documentElement.dataset.theme || "material-light",
  );
  return (
    <label>
      Theme
      <select
        value={theme}
        onChange={(event) => {
          setTheme(event.target.value);
          document.documentElement.dataset.theme = event.target.value;
          localStorage.setItem(
            `wingman-${preferences}-theme`,
            event.target.value,
          );
        }}
      >
        {themes.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Shell({
  title,
  navigation,
  children,
}: {
  title: string;
  navigation: { to: string; label: string; icon: ReactNode }[];
  children: ReactNode;
}) {
  const { meta, endpoint } = useConnection();
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="service-rail" aria-label={`${title} navigation`}>
        <div className="service-brand">
          <span className="wordmark">WINGMAN</span>
          <strong>{title}</strong>
        </div>
        <nav aria-label="Primary">
          {navigation.map((item) => (
            <NavLink key={item.to} to={item.to}>
              {item.icon}
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="rail-footer">
          <NavLink to="/config" aria-label="Config">
            <Settings2 size={18} />
            <span>Config</span>
          </NavLink>
          <NavLink to="/commander" aria-label="Commander">
            <UserRound size={18} />
            <span>Commander</span>
          </NavLink>
          <div className="deployment" title={endpoint}>
            <Cable size={14} />
            <span>{meta?.deployment.label || "Disconnected"}</span>
          </div>
        </div>
      </aside>
      <main id="main" tabIndex={-1}>
        {meta ? (
          children
        ) : (
          <div className="page connection-page">
            <h1>Connect to {title}</h1>
            <ConnectionForm />
          </div>
        )}
      </main>
    </div>
  );
}

export function ErrorNotice({
  error,
  retry,
  observedAt,
}: {
  error: Error | null;
  retry: () => void;
  observedAt?: number;
}) {
  if (!error) return null;
  return (
    <div className="error-notice" role="alert">
      <span>
        {error.message}
        {!!observedAt &&
          ` · Last successful read ${new Date(observedAt).toLocaleTimeString()}`}
      </span>
      <button type="button" onClick={retry}>
        Retry
      </button>
    </div>
  );
}

export function CopyValue({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="copy-value mono"
      title={value}
      onClick={async () => {
        await navigator.clipboard.writeText(value);
        setCopied(true);
      }}
    >
      {copied ? "Copied" : value}
      <span className="sr-only"> Copy to clipboard</span>
    </button>
  );
}

export function bytes(value: number) {
  return new Intl.NumberFormat().format(value) + " B";
}
