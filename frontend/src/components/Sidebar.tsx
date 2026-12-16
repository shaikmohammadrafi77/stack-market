import type { HealthResponse } from "../api/client";
import { NAV_GROUPS, NAV_ITEMS, type View } from "../navigation";
import { Icon } from "./icons";

type Props = {
  view: View;
  onNavigate: (view: View) => void;
  health: HealthResponse | null;
  open: boolean;
  onClose: () => void;
};

export function Sidebar({ view, onNavigate, health, open, onClose }: Props) {
  const online = health?.status === "ok";

  return (
    <aside className={`sidebar${open ? " is-open" : ""}`} aria-label="Primary navigation">
      <div className="sidebar-brand">
        <span className="brand-logo" aria-hidden="true">
          <Icon name="analysis" size={19} strokeWidth={2} />
        </span>
        <span className="brand-text">
          <strong>Stock Predictor</strong>
          <span>Market Intelligence</span>
        </span>
        <button type="button" className="icon-btn sidebar-close" onClick={onClose} aria-label="Close navigation">
          <Icon name="close" size={18} />
        </button>
      </div>

      <nav className="sidebar-nav">
        {NAV_GROUPS.map((group) => {
          const items = NAV_ITEMS.filter((item) => item.group === group.id);
          return (
            <div key={group.id} className="nav-group">
              <span className="nav-group-label">{group.label}</span>
              {items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-item${view === item.id ? " active" : ""}`}
                  aria-current={view === item.id ? "page" : undefined}
                  onClick={() => {
                    onNavigate(item.id);
                    onClose();
                  }}
                >
                  <Icon name={item.icon} size={17} />
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          );
        })}
      </nav>

      <div className="sidebar-footer">
        <div className={`sidebar-status${online ? " ok" : " warn"}`}>
          <span className="status-dot" aria-hidden="true" />
          <span>
            <strong>{online ? "API connected" : health ? `API ${health.status}` : "Connecting…"}</strong>
            <small>{health?.env ? `${health.env} environment` : "Research workspace"}</small>
          </span>
        </div>

        <div className="sidebar-user">
          <span className="avatar" aria-hidden="true">
            AN
          </span>
          <span className="sidebar-user-copy">
            <strong>Analyst</strong>
            <small>Local session</small>
          </span>
          <Icon name="chevronDown" size={15} className="sidebar-user-chevron" />
        </div>
      </div>
    </aside>
  );
}
