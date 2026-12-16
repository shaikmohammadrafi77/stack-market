import type { ReactNode } from "react";
import { Icon, type IconName } from "./icons";

type Props = {
  icon: IconName;
  title: string;
  description: string;
  note?: string;
  action?: ReactNode;
};

export function EmptyState({ icon, title, description, note, action }: Props) {
  return (
    <section className="panel empty-state">
      <span className="empty-state-icon">
        <Icon name={icon} size={26} />
      </span>
      <span className="chip subtle">Not connected in this build</span>
      <h2>{title}</h2>
      <p>{description}</p>
      {note && <p className="empty-state-note">{note}</p>}
      {action && <div className="empty-state-action">{action}</div>}
    </section>
  );
}
