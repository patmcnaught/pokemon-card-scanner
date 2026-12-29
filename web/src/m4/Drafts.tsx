import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { imageUrl, money } from "./api";
import { ops } from "./ops";
import type { DraftRow } from "./ops";

// Local eBay drafts: preview, individual and bulk approval. Approval is not publishing:
// nothing is sent to eBay from here.

const TABS = [
  { id: "ready", label: "Ready to approve" },
  { id: "blocked", label: "Blocked" },
  { id: "approved", label: "Approved" },
  { id: "bulk", label: "Bulk" },
  { id: "all", label: "All" },
] as const;

export function DraftsView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const qc = useQueryClient();
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("ready");
  const all = useQuery({ queryKey: ["drafts"], queryFn: () => ops.drafts("all"), refetchInterval: 15_000 });
  const rows = useMemo(() => (all.data ?? []).filter((r) => tab === "all" || r.state === tab), [all.data, tab]);
  const counts = useMemo(() => {
    const c: Record<string, number> = { all: all.data?.length ?? 0 };
    for (const r of all.data ?? []) c[r.state] = (c[r.state] ?? 0) + 1;
    return c;
  }, [all.data]);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<null | { ids: string[]; approved: boolean }>(null);
  const [msg, setMsg] = useState("");
  const shown = rows.find((r) => r.id === preview) ?? rows[0];
  const toggle = (id: string) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const run = async (ids: string[], approved: boolean, confirmed: boolean) => {
    const r = await ops.approve(ids, approved, confirmed);
    const refused = Object.entries(r.refused);
    setMsg(`${r.changed.length} ${approved ? "approved" : "unapproved"}` +
      (refused.length ? `; ${refused.length} refused (${refused[0][1][0]}${refused.length > 1 ? ", ..." : ""})` : ""));
    setSel(new Set());
    setConfirm(null);
    qc.invalidateQueries({ queryKey: ["drafts"] });
    qc.invalidateQueries({ queryKey: ["batches"] });
  };
  const ask = (ids: string[], approved: boolean) => (ids.length > 1 && approved ? setConfirm({ ids, approved }) : run(ids, approved, false));
  return (
    <div className="drafts">
      <section className="box drafts-list">
        <div className="row">
          <div className="seg">
            {TABS.map((t) => (
              <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => { setTab(t.id); setSel(new Set()); }}>
                {t.label} ({counts[t.id] ?? 0})
              </button>
            ))}
          </div>
          <span className="spacer" />
          {tab === "ready" && rows.length > 0 && (
            <button className="btn sm" onClick={() => ask(sel.size ? [...sel] : rows.map((r) => r.id), true)}>
              Approve {sel.size ? `${sel.size} selected` : `all ${rows.length}`}…
            </button>
          )}
          {tab === "approved" && sel.size > 0 && (
            <button className="btn sm ghost" onClick={() => run([...sel], false, false)}>Unapprove {sel.size}</button>
          )}
        </div>
        <p className="dim small">
          Approving marks a draft as ready to publish later; it does not publish. Publishing stays a separate, explicit step
          (eBay sandbox only in this build).
        </p>
        {msg && <div className="toast-inline">{msg}</div>}
        <div className="tablewrap">
          <table className="grid">
            <thead>
              <tr>
                <th />
                <th>SKU</th>
                <th>Card</th>
                <th>Condition</th>
                <th>Price</th>
                <th>Est. net</th>
                <th>{tab === "ready" || tab === "approved" ? "Title" : "Why not ready"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className={shown?.id === r.id ? "active" : ""} onClick={() => setPreview(r.id)}>
                  <td onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={sel.has(r.id)} onChange={() => toggle(r.id)} aria-label={`select ${r.sku}`} />
                  </td>
                  <td className="mono">{r.sku}</td>
                  <td>{r.name ? `${r.name} · ${r.set ?? ""} #${r.number ?? ""}` : <span className="dim">not identified</span>}</td>
                  <td>{r.condition ?? <span className="warn-t">not reviewed</span>}</td>
                  <td>{r.price_cents ? money(r.price_cents / 100) : "-"}</td>
                  <td>{r.expected_net !== null ? money(r.expected_net) : "-"}</td>
                  <td className="small">
                    {tab === "ready" || tab === "approved" ? r.draft?.title : (r.blockers[0]?.reason ?? r.draft?.problems?.[0] ?? "")}
                    {r.blockers.length > 1 && tab !== "ready" && tab !== "approved" && <span className="dim"> (+{r.blockers.length - 1})</span>}
                  </td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={7} className="empty">Nothing here.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      {shown && <DraftPreview r={shown} onOpenCard={onOpenCard} onApprove={(a) => run([shown.id], a, false)} />}
      {confirm && (
        <BulkApprove n={confirm.ids.length} onCancel={() => setConfirm(null)} onConfirm={() => run(confirm.ids, true, true)} />
      )}
    </div>
  );
}

export function DraftPreview({ r, onOpenCard, onApprove }: { r: DraftRow; onOpenCard?: (id: string) => void; onApprove?: (approved: boolean) => void }) {
  const d = r.draft;
  return (
    <section className="box draft-preview">
      <div className="row">
        <h4 className="grow">Draft preview</h4>
        {onOpenCard && <button className="btn sm ghost" onClick={() => onOpenCard(r.id)}>Card details</button>}
        {onApprove && r.state === "ready" && <button className="btn sm" onClick={() => onApprove(true)}>Approve</button>}
        {onApprove && r.state === "approved" && <button className="btn sm ghost" onClick={() => onApprove(false)}>Unapprove</button>}
      </div>
      <div className="dp-imgs">
        <img src={imageUrl(r.id, "front")} alt="front listing photo" />
        <img src={imageUrl(r.id, "back")} alt="back listing photo" />
      </div>
      {!d ? <div className="empty">No draft yet.</div> : (
        <>
          <div className="dp-title">{d.title}</div>
          <div className="row small">
            <span>Price <b>{d.price !== undefined ? money(d.price) : "-"}</b></span>
            <span>Condition <b>{d.condition ?? "not set"}</b></span>
            <span className={d.ready ? "ok-t" : "warn-t"}>{d.ready ? "ready" : "not ready"}</span>
          </div>
          {d.problems.length > 0 && (
            <ul className="blockers small">
              {d.problems.map((p, i) => <li key={i} className="warn-t">{p}</li>)}
            </ul>
          )}
          {(d.warnings ?? []).length > 0 && (
            <ul className="blockers small">{d.warnings!.map((w, i) => <li key={i} className="dim">{w}</li>)}</ul>
          )}
          {d.aspects && (
            <table className="kvt small">
              <tbody>
                {Object.entries(d.aspects).map(([k, v]) => (
                  <tr key={k}><td>{k}</td><td>{v.join(", ")}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {d.description_html && (
            <div className="dp-desc small">{d.description_html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim()}</div>
          )}
        </>
      )}
    </section>
  );
}

function BulkApprove({ n, onCancel, onConfirm }: { n: number; onCancel: () => void; onConfirm: () => void }) {
  const [ok, setOk] = useState(false);
  return (
    <div className="modal-bg" onClick={onCancel}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Approve {n} drafts?</h3>
        <p className="small">
          Each draft is checked again (identity, finish, condition, price, photos). Cards that fail any check are refused and
          listed. Approval does not publish anything.
        </p>
        <label className="row small">
          <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> I reviewed these drafts
        </label>
        <div className="row">
          <button className="btn" disabled={!ok} onClick={onConfirm}>Approve {n}</button>
          <button className="btn ghost" onClick={onCancel}>Cancel</button>
        </div>
      </div>
    </div>
  );
}
