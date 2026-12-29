import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ops } from "./ops";
import type { Notice } from "./ops";

// Dashboard notifications (bell) plus browser notifications when the owner allows them.
// Only new notices raise a browser notification; repeats of one condition are a single notice.

const SEEN_KEY = "pcs.notices.seen.v1";

function browserNotify(n: Notice) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  try {
    new Notification(n.title, { body: n.body ?? "", tag: `pcs-${n.id}` });
  } catch {
    /* some browsers only allow notifications from a service worker */
  }
}

export function NotificationBell({ onBatch }: { onBatch: (sessionId: string) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notices"], queryFn: ops.notifications, refetchInterval: 20_000 });
  const [open, setOpen] = useState(false);
  const [perm, setPerm] = useState(typeof Notification === "undefined" ? "unsupported" : Notification.permission);
  const first = useRef(true);
  useEffect(() => {
    const items = q.data?.items ?? [];
    const seen = new Set<number>(JSON.parse(localStorage.getItem(SEEN_KEY) || "[]"));
    const fresh = items.filter((n) => !n.read_at && !seen.has(n.id));
    if (!first.current) fresh.forEach(browserNotify);       // never a burst of old notices on page load
    first.current = false;
    if (fresh.length) localStorage.setItem(SEEN_KEY, JSON.stringify([...seen, ...fresh.map((n) => n.id)].slice(-500)));
  }, [q.data]);
  const unread = q.data?.unread ?? 0;
  const markAll = async () => {
    await ops.markRead();
    qc.invalidateQueries({ queryKey: ["notices"] });
  };
  const allow = async () => {
    if (typeof Notification === "undefined") return;
    setPerm(await Notification.requestPermission());
  };
  return (
    <div className="bell-wrap">
      <button className={`bell ${unread ? "has" : ""}`} onClick={() => setOpen((o) => !o)} aria-label={`${unread} unread notifications`}>
        Notices{unread ? <span className="badge">{unread}</span> : null}
      </button>
      {open && (
        <div className="notice-panel" role="dialog" aria-label="Notifications">
          <div className="row">
            <b className="grow">Notifications</b>
            {perm === "default" && <button className="btn sm ghost" onClick={allow}>Browser alerts</button>}
            {unread > 0 && <button className="btn sm ghost" onClick={markAll}>Mark all read</button>}
          </div>
          {perm === "denied" && <div className="dim small">Browser alerts are blocked for this site; notices still appear here.</div>}
          {(q.data?.items ?? []).length === 0 && <div className="empty">No notifications.</div>}
          {(q.data?.items ?? []).map((n) => (
            <div key={n.id} className={`notice sev-${n.severity} ${n.read_at ? "read" : ""}`}>
              <div className="row">
                <b className="grow">{n.title}</b>
                {n.count > 1 && <span className="dim small">x{n.count}</span>}
                <span className="dim small">{new Date(n.updated_at * 1000).toLocaleString()}</span>
              </div>
              {n.body && <div className="small">{n.body}</div>}
              {typeof n.data?.session_id === "string" && (
                <button className="linkbtn" onClick={() => { setOpen(false); onBatch(n.data.session_id as string); }}>Open batch</button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
