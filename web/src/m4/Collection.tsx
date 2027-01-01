// Milestone 11: collection intelligence (every metric drills into its cards) and the private
// correction dataset (verify, development set, revoke). Values come from the shared valuation
// service; reference values are catalog prices, never proceeds.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "./api";

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, { ...init, headers: { "Content-Type": "application/json" } });
  if (!r.ok) {
    let m = r.statusText;
    try { const x = await r.json(); m = typeof x.detail === "string" ? x.detail : JSON.stringify(x.detail ?? x); } catch { /* */ }
    throw new ApiError(r.status, m);
  }
  return r.json();
}

const usd = (v: number | null | undefined) => (v == null ? "-" : `$${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);

interface Row { id: string; sku: string | null; name: string | null; set: string | null; number: string | null; rarity: string | null;
  printing: string | null; condition: string | null; route: string | null; category: string; reference: number | null; floor: number | null;
  confirmed: boolean; slot: (number | null)[]; value_ceiling?: number | null; premium?: string[] }
interface Doc {
  totals: Record<string, number>;
  value: { reference_value_usd: number; reference_value_cards: number; estimated_realizable_net_usd: number; held_minimum_usd: number;
    held_minimum_cards: number; unpriced_cards: number; review_speculative: { cards: number; min_usd: number; max_usd: number } };
  distribution: Record<string, number>;
  by_set: { set: string; cards: number; unique_products: number; reference_value: number; set_size: number | null; completion_pct: number | null; key: string }[];
  by_rarity: { rarity: string; cards: number; key: string }[];
  by_condition: { condition: string; cards: number; key: string }[];
  by_value: { band: string; cards: number; key: string }[];
  duplicates: { product_id: number; name: string; set: string; copies: number; duplicate_value: number }[];
  top_confirmed: Row[]; valuable_unresolved: Row[]; notes: Record<string, string>; computed_seconds: number;
}

function Tile({ n, label, sub, k, onPick, warn }: { n: number | string; label: string; sub?: string; k?: string; onPick: (k: string, l: string) => void; warn?: boolean }) {
  return (
    <button className={`stat ${k ? "click" : ""} ${warn ? "warn" : ""}`} onClick={() => k && onPick(k, label)} disabled={!k}>
      <div className="stat-n">{n}</div><div className="stat-l">{label}</div>{sub && <div className="stat-s">{sub}</div>}
    </button>
  );
}

function Drill({ k, label, onOpenCard, onClose }: { k: string; label: string; onOpenCard: (id: string) => void; onClose: () => void }) {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState("value");
  const size = 100;
  const q = useQuery({ queryKey: ["analytics-drill", k, page, sort],
    queryFn: () => j<{ total: number; rows: Row[] }>(`/analytics/cards?key=${encodeURIComponent(k)}&offset=${page * size}&limit=${size}&sort=${sort}`) });
  const total = q.data?.total ?? 0;
  return (
    <div className="panel col-drill" role="region" aria-label="cards behind this metric">
      <div className="col-drill-h">
        <h3>{label} <span className="dim">{total} cards</span></h3>
        <label className="small">sort <select value={sort} onChange={(e) => { setSort(e.target.value); setPage(0); }} aria-label="sort cards">
          <option value="value">value</option><option value="name">name</option><option value="slot">storage slot</option></select></label>
        <button className="link" onClick={onClose}>close (Esc)</button>
      </div>
      <div className="table-wrap">
        <table className="grid">
          <thead><tr><th>SKU</th><th>Card</th><th>Set</th><th>Rarity</th><th>Printing</th><th>Cond.</th><th>Route</th><th>Reference</th><th>Slot</th></tr></thead>
          <tbody>
            {(q.data?.rows ?? []).map((r) => (
              <tr key={r.id} className="click" onClick={() => onOpenCard(r.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onOpenCard(r.id)}>
                <td className="mono small">{r.sku ?? r.id}</td><td>{r.name ?? <span className="dim">unidentified</span>}{r.number ? <span className="dim"> {r.number}</span> : ""}</td>
                <td className="small">{r.set ?? "-"}</td><td className="small">{r.rarity ?? "-"}</td><td className="small">{r.printing ?? <span className="dim">open</span>}</td>
                <td>{r.condition ?? <span className="dim">-</span>}</td><td className="small">{r.route ?? "-"}</td>
                <td className="num">{r.category === "resolved" ? usd(r.reference) : r.value_ceiling != null ? <span className="dim">up to {usd(r.value_ceiling)}</span>
                  : r.floor != null ? <span className="dim">from {usd(r.floor)}</span> : <span className="dim">-</span>}</td>
                <td className="mono small">{r.slot.filter((x) => x != null).join("-")}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
      {total > size && (
        <div className="pager small">
          <button className="btn ghost sm" disabled={page === 0} onClick={() => setPage(page - 1)}>previous</button>
          <span>{page * size + 1} to {Math.min(total, (page + 1) * size)} of {total}</span>
          <button className="btn ghost sm" disabled={(page + 1) * size >= total} onClick={() => setPage(page + 1)}>next</button>
        </div>)}
    </div>
  );
}

export function CollectionView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const [pick, setPick] = useState<{ k: string; l: string } | null>(null);
  const q = useQuery({ queryKey: ["analytics"], queryFn: () => j<Doc>("/analytics/collection"), refetchInterval: 30000 });
  const d = q.data;
  const onPick = (k: string, l: string) => setPick({ k, l });
  if (q.error) return <div className="panel warn-t">Collection analytics unavailable: {(q.error as Error).message}</div>;
  if (!d) return <div className="panel dim">Loading collection analytics</div>;
  const t = d.totals;
  return (
    <div className="collection-page" onKeyDown={(e) => e.key === "Escape" && setPick(null)}>
      <h2>Collection</h2>
      <div className="stats">
        <Tile n={t.physical_cards} label="Physical cards" k="all" onPick={onPick} />
        <Tile n={t.unique_products} label="Unique products" sub={`${t.identified_cards} identified cards`} onPick={onPick} />
        <Tile n={t.duplicate_copies} label="Duplicate copies" sub={`${t.duplicated_products} products, ${usd(t.duplicate_value_usd)}`} k="duplicates" onPick={onPick} />
        <Tile n={t.needs_review} label="Need a person" k="needs_review" onPick={onPick} warn={t.needs_review > 0} />
        <Tile n={t.valuable_unresolved} label="Possibly valuable, unresolved" k="valuable_unresolved" onPick={onPick} warn={t.valuable_unresolved > 0} />
        <Tile n={t.grading_strong} label="Strong grading candidates" sub={`${t.grading_borderline} borderline, ${t.grading_set_aside} set aside`} k="grading:strong" onPick={onPick} />
      </div>
      <div className="col-grid">
        <section className="panel">
          <h3>Value</h3>
          <dl className="kv">
            <dt>Owned reference value</dt><dd>{usd(d.value.reference_value_usd)} <span className="dim">{d.value.reference_value_cards} resolved cards</span></dd>
            <dt>Estimated net proceeds</dt><dd>{usd(d.value.estimated_realizable_net_usd)} <span className="dim">estimate</span></dd>
            <dt>Held, lowest possible</dt><dd>{usd(d.value.held_minimum_usd)} <span className="dim">{d.value.held_minimum_cards} cards, not in the total</span></dd>
            <dt>Unpriced</dt><dd>{d.value.unpriced_cards} cards</dd>
          </dl>
          <p className="dim small">{d.notes.reference} {d.notes.net} {d.notes.held}</p>
          <h3>Sale route</h3>
          <div className="stats small-stats">
            <Tile n={d.distribution.individual} label="Individual listing" sub={`net ${usd(d.distribution.individual_expected_net_usd)}`} k="route:individual" onPick={onPick} />
            <Tile n={d.distribution.lot} label="Lots" sub={`${usd(d.distribution.lot_realizable_usd)} est.`} k="route:lot" onPick={onPick} />
            <Tile n={d.distribution.bulk} label="Bulk" sub={`${usd(d.distribution.bulk_realizable_usd)} est.`} k="route:bulk" onPick={onPick} />
            <Tile n={d.distribution.held} label="Held" k="route:held" onPick={onPick} />
          </div>
        </section>
        <section className="panel">
          <h3>By value</h3>
          <table className="grid compact"><tbody>{d.by_value.map((b) => (
            <tr key={b.band} className="click" onClick={() => onPick(b.key, `Value ${b.band}`)}><td>{b.band}</td><td className="num">{b.cards}</td></tr>))}</tbody></table>
          <h3>By condition</h3>
          <table className="grid compact"><tbody>{d.by_condition.map((b) => (
            <tr key={b.condition} className="click" onClick={() => onPick(b.key, `Condition ${b.condition}`)}><td>{b.condition}</td><td className="num">{b.cards}</td></tr>))}</tbody></table>
          <h3>By rarity</h3>
          <table className="grid compact"><tbody>{d.by_rarity.slice(0, 14).map((b) => (
            <tr key={b.rarity} className="click" onClick={() => onPick(b.key, `Rarity ${b.rarity}`)}><td>{b.rarity}</td><td className="num">{b.cards}</td></tr>))}</tbody></table>
        </section>
      </div>
      {pick && <Drill key={pick.k} k={pick.k} label={pick.l} onOpenCard={onOpenCard} onClose={() => setPick(null)} />}
      <div className="col-grid">
        <section className="panel">
          <h3>Highest-value confirmed cards</h3>
          <table className="grid compact"><tbody>{d.top_confirmed.slice(0, 12).map((r) => (
            <tr key={r.id} className="click" onClick={() => onOpenCard(r.id)}><td>{r.name}</td><td className="small dim">{r.set}</td><td className="num">{usd(r.reference)}</td></tr>))}
            {!d.top_confirmed.length && <tr><td className="dim">No confirmed, priced cards yet</td></tr>}</tbody></table>
        </section>
        <section className="panel">
          <h3>Possibly valuable, unresolved</h3>
          <p className="dim small">{d.notes.valuable_unresolved}</p>
          <table className="grid compact"><tbody>{d.valuable_unresolved.slice(0, 12).map((r) => (
            <tr key={r.id} className="click" onClick={() => onOpenCard(r.id)}><td>{r.name ?? "unidentified"}</td>
              <td className="small dim">{(r.premium ?? []).slice(0, 2).join(", ")}</td><td className="num dim">up to {usd(r.value_ceiling)}</td></tr>))}
            {!d.valuable_unresolved.length && <tr><td className="dim">None</td></tr>}</tbody></table>
        </section>
      </div>
      <section className="panel">
        <h3>Sets <span className="dim small">{d.notes.completion}</span></h3>
        <div className="table-wrap">
          <table className="grid">
            <thead><tr><th>Set</th><th>Cards</th><th>Unique</th><th>Completion</th><th>Reference value</th></tr></thead>
            <tbody>{d.by_set.slice(0, 60).map((s) => (
              <tr key={s.set} className="click" onClick={() => onPick(s.key, s.set)}>
                <td>{s.set}</td><td className="num">{s.cards}</td><td className="num">{s.unique_products}</td>
                <td>{s.completion_pct != null ? <><span className="bar"><span style={{ width: `${s.completion_pct}%` }} /></span> {s.completion_pct}% <span className="dim small">of {s.set_size}</span></> : <span className="dim">-</span>}</td>
                <td className="num">{usd(s.reference_value)}</td></tr>))}</tbody>
          </table>
        </div>
      </section>
      <section className="panel">
        <h3>Duplicates <span className="dim small">{d.notes.duplicates}</span></h3>
        <table className="grid compact"><tbody>{d.duplicates.slice(0, 20).map((x) => (
          <tr key={x.product_id}><td>{x.name}</td><td className="small dim">{x.set}</td><td className="num">{x.copies} copies</td><td className="num">{usd(x.duplicate_value)}</td></tr>))}
          {!d.duplicates.length && <tr><td className="dim">No duplicate products</td></tr>}</tbody></table>
      </section>
      <p className="dim small">Computed in {d.computed_seconds}s; refreshes when the inventory changes.</p>
    </div>
  );
}

interface Corr { id: number; card_id: string; kind: string; source: string; status: string; reason: string | null; algorithm: string | null;
  confidence: number | null; corrected_product_id: number | null; corrected_printing: string | null; created_at: number;
  original: { product_id: number | null; status: string; printing: string | null }; candidates: { product_id: number; name?: string }[] | null;
  last_replay: { outcome: string; algorithm: string } | null }

export function CorrectionsView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["learning", filter], queryFn: () => j<{ corrections: Corr[]; names: Record<string, string | null>; counts: Record<string, number>; note: string }>(
    `/learning/corrections${filter ? `?status=${filter}` : ""}`) });
  const set = async (id: number, status: string) => {
    setErr(null);
    try { await j(`/learning/corrections/${id}/status`, { method: "POST", body: JSON.stringify({ status }) }); qc.invalidateQueries({ queryKey: ["learning"] }); }
    catch (e) { setErr((e as Error).message); }
  };
  const n = (pid: number | null | undefined) => (pid == null ? "none" : q.data?.names[String(pid)] ?? `#${pid}`);
  return (
    <div className="corrections-page">
      <h2>Corrections</h2>
      <p className="dim small">{q.data?.note} Replay against a newer algorithm with scripts/correction_replay.py on a copy of the database.</p>
      <div className="row-gap">
        {["", "recorded", "verified", "development", "revoked"].map((s) => (
          <button key={s || "all"} className={`btn ghost sm ${filter === s ? "on" : ""}`} onClick={() => setFilter(s)}>{s || "all"} {s ? q.data?.counts[s] ?? "" : ""}</button>))}
      </div>
      {err && <div className="warn-t">{err}</div>}
      <div className="table-wrap">
        <table className="grid">
          <thead><tr><th>When</th><th>Card</th><th>Kind</th><th>Predicted</th><th>Corrected</th><th>Reason</th><th>Algorithm</th><th>Last replay</th><th>Status</th><th></th></tr></thead>
          <tbody>{(q.data?.corrections ?? []).map((c) => (
            <tr key={c.id}>
              <td className="small">{new Date(c.created_at * 1000).toLocaleString()}</td>
              <td><button className="link mono" onClick={() => onOpenCard(c.card_id)}>{c.card_id}</button></td>
              <td>{c.kind}</td>
              <td className="small">{n(c.original.product_id)}{c.original.printing ? ` · ${c.original.printing}` : ""}<div className="dim">{c.original.status}{c.confidence != null ? ` · ${c.confidence}` : ""}</div></td>
              <td className="small">{n(c.corrected_product_id)}{c.corrected_printing ? ` · ${c.corrected_printing}` : ""}</td>
              <td className="small">{c.reason}</td><td className="small mono">{c.algorithm ?? "-"}</td>
              <td className="small">{c.last_replay ? `${c.last_replay.outcome} (${c.last_replay.algorithm})` : <span className="dim">not replayed</span>}</td>
              <td><span className={`tag lc-${c.status}`}>{c.status}</span></td>
              <td className="small">
                {c.status === "recorded" && <button className="link" onClick={() => set(c.id, "verified")}>verify</button>}
                {c.status === "verified" && <button className="link" onClick={() => set(c.id, "development")}>add to development set</button>}
                {c.status !== "revoked" && <button className="link" onClick={() => set(c.id, "revoked")}>revoke</button>}
              </td>
            </tr>))}
            {!q.data?.corrections.length && <tr><td colSpan={10} className="dim">No corrections recorded yet. Corrections made in Review appear here.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
