// Milestone 10 physical calibration scans: start a calibration scan (never inventory: no SKU,
// no slot, no price, no draft, no eBay), follow its batches, and read the reconciliation with the
// inventory (existing physical card, possible, unseen, unresolved) and the calibration report.
// A person's decisions are stored with the calibration data only; inventory is never changed.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, imageUrl } from "./api";
import { axisLabel } from "./gradingApi";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* not json */
    }
    throw new ApiError(r.status, msg);
  }
  return r.json();
}
const post = <T,>(p: string, b: unknown) => req<T>(p, { method: "POST", body: JSON.stringify(b) });

interface Geo { verdict: string; n: number; mean: number | null; max: number | null; cut: number | null; flipped: boolean }
interface Surf { verdict?: string; score?: number | null; cohort_margin?: number | null }
interface Ev { score?: number; same_product?: boolean; same_set_number?: boolean; sift_inliers?: number; phash_distance?: number | null; geometry?: Geo; rejected?: string;
  surface?: Surf; margin?: number | null; order_consistent?: boolean }
interface Rec {
  id: string; run: number; class: "existing" | "possible" | "unseen" | "unresolved"; why: string; name: string | null;
  set: string | null; number: string | null; match?: string; match_kind?: string; match_card?: string; match_sku?: string | null;
  match_name?: string | null; match_slot?: (number | null)[]; evidence?: Ev; competing: (Ev & { ref: string; sku?: string | null; name?: string | null })[];
  group: string; split: string; decision?: { decision: string; target?: string | null } | null;
}
interface CalCard {
  id: string; batch_id: string; run: number; position: number; status: string; pair_status: string; error?: string | null;
  checksums_ok?: number | null; ident: { status?: string; confidence?: number; product?: { name: string; set_name: string; number: string } | null };
  centering: Record<string, { status?: string; confidence?: string; axes: Record<string, { status: string; ratio?: string; uncertainty_pts?: number; why?: string }> }>;
  condition: { suggested?: string | null; confidence?: string };
  reconcile: Rec | null;
}
interface RunRep {
  sheets: number; paired: number; quarantined: number; missing: number; checksum_mismatch: number; identified: number;
  identification_rate: number | null; classes: Record<string, number>; centering_coverage: Record<string, [number, number]>;
  centering_confidence: Record<string, number>; manual_calibration: { id: string; position: number; name: string | null; axes: string[] }[];
  condition: Record<string, number>; split: Record<string, number>;
}
interface Report {
  version: string; batches: { batch_id: string; run: number; status: string; registered_at: number; expected_sheets: number | null; summary?: Record<string, unknown> }[];
  runs: Record<string, RunRep>; inventory_not_seen: string[];
  repeat: { pairs: number; same_identification: number; same_condition_suggestion: number; same_position: number; centering_axes_both: number;
            centering_agree: number; centering_mean_diff: number | null; centering_p95_diff: number | null; centering_max_diff: number | null };
}

const CLASS_LABEL: Record<string, string> = {
  existing: "Existing card", possible: "Possible match: confirm", unseen: "Previously unseen", unresolved: "Unresolved identity",
};
const pct = (a: number, b: number) => (b ? `${Math.round((100 * a) / b)}%` : "n/a");

export function CalscanView() {
  const qc = useQueryClient();
  const [run, setRun] = useState(1);
  const [sheets, setSheets] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");
  const rep = useQuery({ queryKey: ["calscan-report"], queryFn: () => req<Report>("/calscan/report"), refetchInterval: 10_000 });
  const cards = useQuery({ queryKey: ["calscan-cards"], queryFn: () => req<{ cards: CalCard[] }>("/calscan/cards"), refetchInterval: 10_000 });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["calscan-report"] }); qc.invalidateQueries({ queryKey: ["calscan-cards"] }); };
  const guard = async (f: () => Promise<string>) => {
    setBusy(true);
    try { setMsg(await f()); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); refresh(); }
  };
  const start = () => guard(async () => {
    const r = await post<{ batch_id: string }>("/calscan/start", { run, expected_sheets: sheets ? parseInt(sheets, 10) : null });
    return `Calibration scan started: ${r.batch_id} (run ${run}). It stays out of inventory; Sol fetches it when the scan finishes.`;
  });
  const resolve = (id: string, decision: string | null, target?: string) =>
    guard(async () => { await post(`/calscan/cards/${encodeURIComponent(id)}/resolve`, { decision, target }); return `${id}: ${decision ?? "decision cleared"}`; });

  const r = rep.data;
  const rows = (cards.data?.cards ?? []).filter((c) => !filter || (c.reconcile?.class ?? c.status) === filter);
  return (
    <div className="calscan-page">
      <section className="box">
        <h4>Calibration scan (isolated from inventory)</h4>
        <div className="small dim">
          Calibration batches get temporary ids from the batch and feed position, never a SKU or storage slot, never a price,
          draft or eBay listing, and cannot be imported into inventory. Originals and their checksums are kept.
        </div>
        <div className="row wrap">
          <div className="seg" role="group" aria-label="calibration run">
            <button className={run === 1 ? "on" : ""} onClick={() => setRun(1)}>First pass</button>
            <button className={run === 2 ? "on" : ""} onClick={() => setRun(2)}>Repeat scan (same order)</button>
          </div>
          <input className="sm-in" placeholder="sheets" value={sheets} aria-label="sheets in the feeder"
            onChange={(e) => setSheets(e.target.value.replace(/[^0-9]/g, ""))} title="Cards in this load (helps detect skipped sheets)" />
          <button className="btn sm" disabled={busy} onClick={start}>Start calibration scan (600 DPI duplex)</button>
          <button className="btn sm ghost" disabled={busy} onClick={() => guard(async () => { await post("/scanner/scan/cancel", {}); return "Cancel requested"; })}>Cancel</button>
          <button className="btn sm ghost" disabled={busy} onClick={() => guard(async () => { await post("/transfer/now", {}); return "Fetching finished scans now"; })}>Fetch now</button>
          <button className="btn sm ghost" disabled={busy} onClick={() => guard(async () => { await post("/calscan/reconcile", {}); return "Reconciled again"; })}>Reconcile again</button>
          <a className="btn sm ghost" href="/api/calscan/export" download="calibration-scans.json">Export report (private)</a>
        </div>
        {msg && <div className="toast-inline small">{msg}</div>}
        <table className="grid small cal-batches">
          <thead><tr><th>Batch</th><th>Run</th><th>Status</th><th>Sheets</th><th>Paired</th><th>Quarantined</th><th>Missing</th><th>Checksums</th></tr></thead>
          <tbody>
            {(r?.batches ?? []).map((b) => {
              const s = (b.summary || {}) as Record<string, number>;
              return (
                <tr key={b.batch_id}>
                  <td className="mono">{b.batch_id}</td><td>{b.run === 1 ? "first" : "repeat"}</td><td>{b.status}</td>
                  <td>{s.sheets ?? "-"}{b.expected_sheets ? ` of ${b.expected_sheets}` : ""}</td><td>{s.paired ?? "-"}</td>
                  <td>{s.quarantined ?? "-"}</td><td>{s.missing ?? "-"}</td>
                  <td>{s.checksum_mismatch ? <span className="err-t">{s.checksum_mismatch} mismatch</span> : s.sheets != null ? "ok" : "-"}</td>
                </tr>
              );
            })}
            {!r?.batches?.length && <tr><td colSpan={8} className="empty">No calibration scans yet</td></tr>}
          </tbody>
        </table>
      </section>
      {r && Object.entries(r.runs).map(([k, x]) => (
        <section className="box" key={k}>
          <h4>{k === "1" ? "First pass" : "Repeat scan"}: results</h4>
          <div className="cal-sum small">
            <div>Physical cards scanned <b>{x.sheets}</b> · paired front/back <b>{x.paired}</b> ({pct(x.paired, x.sheets)}) · quarantined {x.quarantined} · missing {x.missing}</div>
            <div>Identified <b>{x.identified}</b> of {x.paired} ({pct(x.identified, x.paired)})</div>
            <div>Existing cards <b>{x.classes.existing}</b> · possible (confirm) <b>{x.classes.possible}</b> · previously unseen <b>{x.classes.unseen}</b> · unresolved <b>{x.classes.unresolved}</b></div>
            <div>Dataset: development {x.split.development} · validation {x.split.validation} · excluded until resolved {x.split.excluded}</div>
            <div>Centering coverage: {Object.entries(x.centering_coverage).map(([a, [m, n]]) => `${a.replace("_", "/").replace("left/right", "L/R").replace("top/bottom", "T/B")} ${m}/${n}`).join(" · ")}</div>
            <div>Measurement confidence: {Object.entries(x.centering_confidence).map(([a, n]) => `${a} ${n}`).join(" · ")}</div>
            <div>Condition (measurements only, no model): {Object.entries(x.condition).map(([a, n]) => `${a} ${n}`).join(" · ")}</div>
            <div>Cards needing manual calibration: <b>{x.manual_calibration.length}</b></div>
          </div>
        </section>
      ))}
      {r && r.repeat.pairs > 0 && (
        <section className="box small">
          <h4>Repeat-scan consistency</h4>
          {r.repeat.pairs} cards seen in both runs · same identification {r.repeat.same_identification} · same feed position {r.repeat.same_position} ·
          same condition suggestion {r.repeat.same_condition_suggestion} · centering axes on both {r.repeat.centering_axes_both}, agree within uncertainty {r.repeat.centering_agree}
          {" "}(mean difference {r.repeat.centering_mean_diff ?? "n/a"}, p95 {r.repeat.centering_p95_diff ?? "n/a"}, max {r.repeat.centering_max_diff ?? "n/a"} points)
        </section>
      )}
      {r && r.inventory_not_seen.length > 0 && Object.keys(r.runs).length > 0 && (
        <div className="small dim">Inventory records not confirmed in the calibration scans (not found, or only a possible match): {r.inventory_not_seen.join(", ")}</div>
      )}
      <section className="box">
        <div className="row">
          <h4>Reconciliation</h4>
          <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="class filter">
            <option value="">All cards</option>
            {Object.entries(CLASS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="table-wrap">
          <table className="grid calscan-tab">
            <thead><tr><th>Run</th><th>Pos</th><th>Scan</th><th>Identified</th><th>Result</th><th>Existing record</th><th>Evidence</th><th>Competing</th><th>Centering</th><th></th></tr></thead>
            <tbody>
              {rows.map((c) => {
                const x = c.reconcile;
                const g = x?.evidence?.geometry;
                const need = Object.entries(c.centering).flatMap(([s, m]) => Object.entries(m.axes || {}).filter(([, a]) => a.status !== "measured").map(([k]) => `${s} ${axisLabel(k)}`));
                return (
                  <tr key={c.id} className={`cls-${x?.class ?? c.status}`}>
                    <td>{c.run === 1 ? "1" : "2"}</td>
                    <td className="mono">{c.position}</td>
                    <td>{c.status === "paired" ? <img className="gr-thumb" src={`/api/calscan/cards/${encodeURIComponent(c.id)}/image/front?size=160`} alt="" loading="lazy" /> : <span className="warn-t small">{c.status}: {c.error}</span>}</td>
                    <td className="small">{c.ident?.product ? <>{c.ident.product.name}<div className="dim">{c.ident.product.set_name} {c.ident.product.number}</div></> : <span className="dim">{c.ident?.status ?? "pending"}</span>}</td>
                    <td><span className={`tag cs-${x?.class}`}>{x ? CLASS_LABEL[x.class] : "pending"}</span><div className="dim small">{x?.why}</div>
                      {x && <div className="dim small">{x.split}</div>}</td>
                    <td className="small">{x?.match_card ? <>
                      {x.match_kind === "inventory" && <img className="gr-thumb" src={imageUrl(x.match_card, "front", false, "thumb")} alt="" loading="lazy" />}
                      <div className="mono">{x.match_sku ?? x.match_card}</div><div>{x.match_name}</div></> : ""}</td>
                    <td className="small mono">{x?.evidence ? <>
                      {x.evidence.same_product ? "same product · " : x.evidence.same_set_number ? "same set/number · " : ""}SIFT {x.evidence.sift_inliers}
                      {g && <div>borders {g.verdict} n={g.n} mean {g.mean ?? "-"} max {g.max ?? "-"} mm{g.flipped ? " (180°)" : ""}</div>}
                      {x.evidence.surface?.verdict && x.evidence.surface.verdict !== "unavailable" && (
                        <div>back surface {x.evidence.surface.verdict} {x.evidence.surface.score ?? ""}</div>)}
                      {x.evidence.margin != null && <div>margin {x.evidence.margin} over the next record</div>}
                      {x.evidence.order_consistent && <div className="dim">feed order consistent (supporting only)</div>}</> : ""}</td>
                    <td className="small">{(x?.competing ?? []).slice(0, 3).map((k) => (
                      <div key={k.ref} className="dim">{k.sku ?? k.ref.slice(4)} {k.rejected ? `(rejected: ${k.rejected})` : `(${k.geometry?.verdict}, SIFT ${k.sift_inliers}${k.surface?.verdict && k.surface.verdict !== "unavailable" ? `, back ${k.surface.verdict}` : ""})`}</div>))}</td>
                    <td className="small">{need.length ? <span className="warn-t">needs {need.length}</span> : "complete"}</td>
                    <td className="small">
                      {x?.class === "possible" && x.match_card && x.match_kind === "inventory" && (
                        <button className="link" onClick={() => resolve(c.id, "existing", x.match_card)}>confirm match</button>)}
                      {x?.class === "possible" && x.match_card && x.match_kind === "calibration" && (
                        <button className="link" onClick={() => resolve(c.id, "same_as", x.match_card)}>confirm same card</button>)}
                      {x && x.class !== "unseen" && <button className="link" onClick={() => resolve(c.id, "unseen")}>mark unseen</button>}
                      {x?.decision && <button className="link dim" onClick={() => resolve(c.id, null)}>clear decision</button>}
                    </td>
                  </tr>
                );
              })}
              {!rows.length && <tr><td colSpan={10} className="empty">{cards.isLoading ? "Loading…" : "No calibration cards yet"}</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
