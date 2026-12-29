import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { money } from "./api";
import { ops, STATE_CLASS } from "./ops";
import type { BatchProgress, QuarantineSheet } from "./ops";

// Batch progress and completion, every sheet's state and blocking reasons, and quarantine
// resolution in the browser (no terminal needed).

export function BatchesView({ onOpenCard, onReview }: { onOpenCard: (id: string) => void; onReview: (id: string) => void }) {
  const q = useQuery({ queryKey: ["batches"], queryFn: ops.batches, refetchInterval: 10_000 });
  const [sel, setSel] = useState<string | null>(() => localStorage.getItem("pcs.batch.sel"));
  const batches = q.data ?? [];
  const current = (sel && batches.some((b) => b.session_id === sel) ? sel : null) ?? batches[0]?.session_id ?? null;
  if (q.isLoading) return <div className="empty big">Loading batches…</div>;
  if (q.isError) return <div className="error-box">Batches unavailable: {(q.error as Error).message}</div>;
  if (!batches.length) return <div className="empty big">No batches yet. Scanned batches appear here as soon as Sol receives them.</div>;
  return (
    <div className="batches">
      <section className="box batch-list">
        <h4>Batches</h4>
        {batches.map((b) => (
          <button key={b.session_id} className={`batch-row ${current === b.session_id ? "on" : ""}`} onClick={() => setSel(b.session_id)}>
            <div className="row">
              <span className="mono grow">{b.session_id}</span>
              <span className={`state ${STATE_CLASS[b.state] ?? ""}`}>{b.state}</span>
            </div>
            <Progress b={b} />
          </button>
        ))}
      </section>
      {current && <BatchDetail id={current} onOpenCard={onOpenCard} onReview={onReview} />}
    </div>
  );
}

function Progress({ b }: { b: BatchProgress }) {
  const c = b.counts;
  const seg = (n: number, cls: string, title: string) =>
    n > 0 ? <span className={`seg-${cls}`} style={{ flexGrow: n }} title={`${title}: ${n}`} /> : null;
  const done = c.draft_ready + c.approved;
  return (
    <>
      <div className="pbar">
        {seg(c.approved, "ok2", "approved")}
        {seg(c.draft_ready, "ok", "draft-ready")}
        {seg(c.bulk, "bulk", "bulk")}
        {seg(Math.max(0, c.blocked - c.bulk - c.quarantined - c.review - c.processing - c.failed - c.missing), "info", "awaiting review (condition, finish)")}
        {seg(c.review, "warn", "identification review")}
        {seg(c.quarantined + c.missing + c.failed, "err", "quarantined, missing or failed")}
        {seg(c.processing, "proc", "processing")}
      </div>
      <div className="dim small">
        {c.sheets} sheets · {c.identified} identified · {done} ready/approved · {c.bulk} bulk · {c.review} review · {c.quarantined} quarantined
        {c.processing ? ` · ${c.processing} processing` : ""}
        {c.failed ? ` · ${c.failed} failed` : ""}
      </div>
    </>
  );
}

function BatchDetail({ id, onOpenCard, onReview }: { id: string; onOpenCard: (id: string) => void; onReview: (id: string) => void }) {
  const qc = useQueryClient();
  const cards = useQuery({ queryKey: ["batchcards", id], queryFn: () => ops.batchCards(id), refetchInterval: 10_000 });
  const quar = useQuery({ queryKey: ["quarantine", id], queryFn: () => ops.quarantine(id), refetchInterval: 15_000 });
  const [msg, setMsg] = useState("");
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["batchcards", id] });
    qc.invalidateQueries({ queryKey: ["quarantine", id] });
    qc.invalidateQueries({ queryKey: ["batches"] });
  };
  const failedOrUnresolved = (cards.data ?? []).filter((c) => c.blockers.some((b) => b.stage === "review" || b.reason.includes("failed")));
  const reprocess = async (how: "second_pass" | "full") => {
    const ids = failedOrUnresolved.map((c) => c.id);
    if (!ids.length) return;
    const r = await ops.reprocess(ids, how);
    setMsg(`${r.queued.length} queued for ${how === "second_pass" ? "a thorough second pass" : "identification again"}` +
      (Object.keys(r.skipped).length ? `, ${Object.keys(r.skipped).length} skipped` : ""));
    refresh();
  };
  return (
    <section className="box batch-detail">
      <div className="row">
        <h4 className="grow">
          Batch <span className="mono">{id}</span>
        </h4>
        {failedOrUnresolved.length > 0 && (
          <>
            <button className="btn sm ghost" onClick={() => reprocess("second_pass")} title="Thorough second pass on unresolved cards (same records)">
              Second pass on {failedOrUnresolved.length} unresolved
            </button>
          </>
        )}
      </div>
      {msg && <div className="toast-inline">{msg}</div>}
      {(quar.data ?? []).length > 0 && (
        <div className="quarantine">
          <h4>Quarantined sheets ({quar.data!.length})</h4>
          <p className="dim small">
            The scanner's images for these sheets could not be paired with certainty. Each keeps its storage slot. Pick the
            front and the back from the sheet's own images.
          </p>
          {quar.data!.map((s) => (
            <QuarantineResolver key={s.card_id} s={s} onDone={(m) => { setMsg(m); refresh(); }} />
          ))}
        </div>
      )}
      <div className="tablewrap">
        <table className="grid">
          <thead>
            <tr>
              <th>#</th>
              <th>SKU</th>
              <th>Card</th>
              <th>Status</th>
              <th>Price</th>
              <th>Why it is not ready</th>
            </tr>
          </thead>
          <tbody>
            {(cards.data ?? []).map((c) => (
              <tr key={c.id} onClick={() => onOpenCard(c.id)}>
                <td className="mono">{(c.scan_seq ?? 0) + 1}</td>
                <td className="mono">{c.sku}</td>
                <td>{c.name ? `${c.name} · ${c.set ?? ""} #${c.number ?? ""}` : <span className="dim">not identified</span>}</td>
                <td>
                  {c.approved ? <span className="state st-ok">approved</span> : c.draft_ready ? <span className="state st-ok">draft ready</span>
                    : c.bulk ? <span className="state">bulk</span> : <span className="state st-info">{c.status}</span>}
                </td>
                <td>{c.price_cents ? money(c.price_cents / 100) : "-"}</td>
                <td className="small">
                  {c.blockers.length === 0 ? <span className="dim">-</span> : (
                    <ul className="blockers">
                      {c.blockers.map((b, i) => (
                        <li key={i}>
                          <span className="dim">{b.stage}:</span> {b.reason}
                          {b.stage === "review" && (
                            <button className="linkbtn" onClick={(e) => { e.stopPropagation(); onReview(c.id); }}>review</button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function QuarantineResolver({ s, onDone }: { s: QuarantineSheet; onDone: (msg: string) => void }) {
  const [front, setFront] = useState<string | null>(s.files[0]?.name ?? null);
  const [back, setBack] = useState<string | null>(s.files[1]?.name ?? null);
  const [err, setErr] = useState("");
  const act = async (action: "pair" | "front_only" | "not_a_card") => {
    setErr("");
    try {
      await ops.resolve(s.card_id, action, front ?? undefined, back ?? undefined);
      onDone(action === "not_a_card" ? `Sheet ${s.sku}: marked not a card` : `Sheet ${s.sku}: resolved, identifying now`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="qsheet">
      <div className="row">
        <b className="mono">{s.sku}</b>
        <span className="dim small grow">feed #{(s.scan_seq ?? 0) + 1} · {s.reason}</span>
      </div>
      <div className="qimgs">
        {s.files.map((f) => (
          <figure key={f.n} className={`qimg ${front === f.name ? "is-front" : ""} ${back === f.name ? "is-back" : ""}`}>
            <img src={f.url} alt={f.name} loading="lazy" />
            <figcaption className="small">
              <span className="mono">{f.name.slice(-14)}</span>
              <span className="row">
                <button className={`chip ${front === f.name ? "on" : ""}`} onClick={() => { setFront(f.name); if (back === f.name) setBack(null); }}>Front</button>
                <button className={`chip ${back === f.name ? "on" : ""}`} onClick={() => { setBack(f.name); if (front === f.name) setFront(null); }}>Back</button>
              </span>
            </figcaption>
          </figure>
        ))}
      </div>
      <div className="row">
        <button className="btn sm" disabled={!front || !back} onClick={() => act("pair")}>Pair front and back</button>
        <button className="btn sm ghost" disabled={!front} onClick={() => act("front_only")}>Front only (no usable back)</button>
        <button className="btn sm ghost" onClick={() => act("not_a_card")}>Not a card (blank or extra page)</button>
        {err && <span className="warn-t small">{err}</span>}
      </div>
    </div>
  );
}
