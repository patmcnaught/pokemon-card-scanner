import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { money, review, workspace } from "./api";
import { ops } from "./ops";

export function DashboardView({ onQueue }: { onQueue: (queue: string) => void }) {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: workspace.dashboard, refetchInterval: 10_000 });
  const m = useQuery({ queryKey: ["rmetrics"], queryFn: review.metrics, refetchInterval: 30_000 });
  if (q.isLoading) return <div className="empty big">Loading dashboard…</div>;
  if (q.isError || !q.data) return <div className="error-box">Dashboard unavailable: {(q.error as Error)?.message}</div>;
  const d = q.data;
  const c = d.counts;
  const ai = d.ai;
  const eff = m.data?.overall;
  const pct = (n: number) => (c.total ? `${Math.round((100 * n) / c.total)}%` : "-");
  return (
    <div className="dash">
      <div className="dash-row status-row">
        <Pill ok={d.connectivity.sol.ok} label="Sol" detail="this machine" />
        <Pill
          ok={d.connectivity.scanner.probed ? !!d.connectivity.scanner.available : null}
          label="Scanner"
          detail={d.connectivity.scanner.probed ? (d.connectivity.scanner.available ? "connected" : "offline") : "not probed"}
        />
        <Pill ok={d.connectivity.local_ai.ok} label="Local AI" detail={ai.ollama.ok ? `${ai.ollama.loaded.length} model(s) loaded` : "Ollama unreachable"} />
        <Pill ok={!ai.cloud.enabled} label="Cloud AI" detail={ai.cloud.enabled ? "ENABLED" : `disabled · $${ai.cloud.spend_usd.toFixed(2)} spent`} />
        <span className="spacer" />
        <span className="dim small">
          Batch {d.current_batch ? <span className="mono">{d.current_batch.id}</span> : "none"} · mode <b>{ai.mode}</b>
        </span>
      </div>

      <div className="dash-grid">
        <section className="box">
          <h4>Pipeline</h4>
          <div className="funnel">
            <Stat n={c.total} label="Cards in inventory" />
            <Stat n={c.awaiting_processing} label="Awaiting processing" />
            <Stat n={c.identified} label="Identified (product)" sub={pct(c.identified)} />
            <Stat n={c.fully_resolved} label="Fully resolved" sub={`${pct(c.fully_resolved)} · product + printing`} accent />
            <Stat n={c.awaiting_identification_review} label="Need identification" onClick={() => onQueue("candidates")} />
            <Stat n={c.needs_finish} label="Finish to confirm" onClick={() => onQueue("finish")} />
            <Stat n={c.needs_edition} label="Edition to confirm" onClick={() => onQueue("edition")} />
            <Stat n={c.needs_condition} label="Condition to assess" onClick={() => onQueue("condition")} />
            <Stat n={c.image_exceptions} label="Image exceptions" onClick={() => onQueue("image")} warn={c.image_exceptions > 0} />
            <Stat n={c.drafts_ready} label="Drafts ready" />
            <Stat n={c.approved} label="Approved to publish" />
            <Stat n={c.active_listings} label="Active listings" />
            <Stat n={c.sold} label="Sold" />
          </div>
        </section>

        <section className="box">
          <h4>Value</h4>
          <table className="kvt">
            <tbody>
              <tr>
                <td>Reference market value (resolved cards)</td>
                <td className="num">{money(d.value.reference_value)} <span className="dim">{d.value.reference_value_cards} cards</span></td>
              </tr>
              <tr>
                <td>Estimated realizable net</td>
                <td className="num accent">{money(d.value.estimated_realizable_net)}</td>
              </tr>
              <tr>
                <td>Confirmed listing value</td>
                <td className="num">{money(d.value.confirmed_listing_value)}</td>
              </tr>
              <tr>
                <td>Held cards, minimum (not in the total)</td>
                <td className="num dim">{money(d.value.held_minimum)} <span className="dim">{d.value.held_minimum_cards} cards</span></td>
              </tr>
              <tr>
                <td>eBay valuation · actual sales</td>
                <td className="num dim">{d.value.ebay_valuation == null ? "none yet" : money(d.value.ebay_valuation)} · {d.value.actual_sales == null ? "none yet" : money(d.value.actual_sales)}</td>
              </tr>
            </tbody>
          </table>
          <p className="dim small">
            {d.value.notes.reference}. {d.value.notes.realizable}.
          </p>
          {d.value.review_speculative.cards > 0 && (
            <p className="dim small">
              Review information, not owned value: {d.value.review_speculative.cards} unresolved cards could be worth
              {" "}{money(d.value.review_speculative.min_usd)} to {money(d.value.review_speculative.max_usd)} depending on what they turn out to be.
            </p>
          )}
        </section>

        <section className="box">
          <h4>Processing and local AI</h4>
          <table className="kvt">
            <tbody>
              <tr>
                <td>Queue depth</td>
                <td className="num">
                  {Object.entries(ai.processing.queue_depth).map(([k, v]) => `${k} ${v}`).join(" · ") || "empty"}
                </td>
              </tr>
              <tr>
                <td>Throughput (10 min)</td>
                <td className="num">{ai.processing.cards_per_minute_10min} cards/min</td>
              </tr>
              <tr>
                <td>Remaining time</td>
                <td className="num">{ai.processing.eta_minutes != null ? `${ai.processing.eta_minutes} min` : "-"}</td>
              </tr>
              <tr>
                <td>Average recognition time</td>
                <td className="num">{ai.stats_since_start.avg_seconds_per_card ?? "-"} s</td>
              </tr>
              <tr>
                <td>Escalations (qwen3-vl:32b)</td>
                <td className="num">
                  {ai.stats_since_start.escalations ?? 0}
                  {ai.stats_since_start.escalation_rate != null ? ` (${Math.round(100 * (ai.stats_since_start.escalation_rate as number))}%)` : ""}
                </td>
              </tr>
              {Object.entries(ai.models).map(([role, mm]) => (
                <tr key={role}>
                  <td>{role === "reader" ? "Reader model" : "Escalation model"}</td>
                  <td className="num">
                    <span className="mono">{mm.name}</span>{" "}
                    <span className={mm.installed ? "ok-t" : "err-t"}>{mm.installed ? (mm.loaded ? `loaded ${mm.loaded.size_gb} GB` : "installed") : "missing"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="box">
          <h4>Review effort (measured)</h4>
          {eff && eff.cards_reviewed > 0 ? (
            <table className="kvt">
              <tbody>
                <tr>
                  <td>Cards reviewed</td>
                  <td className="num">{eff.cards_reviewed}</td>
                </tr>
                <tr>
                  <td>Median / P95 per card</td>
                  <td className="num">
                    {eff.median_seconds_per_card} s / {eff.p95_seconds_per_card} s
                  </td>
                </tr>
                <tr>
                  <td>Cards per active minute</td>
                  <td className="num">{eff.cards_per_minute}</td>
                </tr>
                <tr>
                  <td>Identification minutes per 1,000 cards</td>
                  <td className="num accent">{eff.human_minutes_per_1000_cards_identification ?? "-"}</td>
                </tr>
              </tbody>
            </table>
          ) : (
            <p className="dim">No review sessions measured yet. Start a session in Review to measure active time.</p>
          )}
          {eff?.effort_categories && (
            <div className="effort">
              {Object.entries(eff.effort_categories).map(([k, v]) => (
                <div key={k}>
                  <span className="dim small">{k.replace(/_/g, " ")}</span> <b>{v}</b>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="box span2">
          <h4>Review queues</h4>
          <div className="queues">
            {Object.entries(d.review_queues).map(([k, v]) => (
              <button key={k} className="qbtn" onClick={() => onQueue(k)} disabled={v === 0}>
                <b>{v}</b> {k.replace(/_/g, " ")}
              </button>
            ))}
          </div>
        </section>

        <ValuePanel />
        <ScannerPanel />
        <OpsMetricsPanel />
      </div>
    </div>
  );
}

function ValuePanel() {
  const v = useQuery({ queryKey: ["valuation"], queryFn: ops.valuation, refetchInterval: 30_000 });
  const x = v.data;
  return (
    <section className="box span2">
      <h4>Inventory value</h4>
      {!x ? <div className="dim small">Loading…</div> : (
        <div className="value-grid">
          <table className="kvt small">
            <tbody>
              <tr><td>Total reference market value</td><td><b>{money(x.reference_value_usd)}</b> <span className="dim">({x.reference_value_cards} of {x.cards} cards priced)</span></td></tr>
              <tr><td>Estimated realizable net</td><td><b>{money(x.estimated_realizable_net_usd)}</b> <span className="dim">estimate</span></td></tr>
              <tr><td>Individual listings</td><td>{x.individual_listing.cards} cards · {money(x.individual_listing.reference_value)} reference · {money(x.individual_listing.expected_net)} est. net</td></tr>
              <tr><td>Lots</td><td>{x.lot.cards} cards · {money(x.lot.reference_value)} reference · {money(x.lot.realizable)} est.</td></tr>
              <tr><td>Bulk</td><td>{x.bulk.cards} cards · {money(x.bulk.reference_value)} reference · {money(x.bulk.realizable)} est.</td></tr>
              <tr><td>Confirmed listing value</td><td>{money(x.confirmed_listing_value_usd)} <span className="dim">identity and condition confirmed</span></td></tr>
              <tr><td>Held, minimum (not in the total)</td><td>{money(x.held_minimum_usd)} <span className="dim">{x.held_minimum_cards} cards waiting on finish or variant; {x.unpriced_cards} unpriced</span></td></tr>
              <tr><td>Held (needs a decision)</td><td>{x.held.cards} {Object.keys(x.held.by_reason).length ? <span className="dim">({Object.entries(x.held.by_reason).map(([k, n]) => `${k}: ${n}`).join(", ")})</span> : null}</td></tr>
              <tr><td>Cards requiring attention</td><td>{x.cards_requiring_attention}</td></tr>
              <tr><td>Condition</td><td title={x.condition.note}>{x.condition.person_confirmed} confirmed by you · {x.condition.assessed} provisional suggestions{Object.keys(x.condition.provisional_suggestions).length ? <span className="dim"> ({Object.entries(x.condition.provisional_suggestions).map(([k, n]) => `${k}: ${n}`).join(", ")})</span> : null} · {x.condition.validated_against_known_condition} validated</td></tr>
              <tr><td>Processing complete</td><td>{x.processing_complete_pct ?? "-"}%</td></tr>
              <tr><td>Estimated remaining human effort</td><td title={x.estimate_basis}>{x.estimated_remaining_human_minutes} min <span className="dim">estimate</span></td></tr>
              <tr><td>eBay valuation · realized proceeds</td><td className="dim">{x.ebay_valuation_usd ?? "none yet"} · {x.realized_proceeds_usd ?? "none yet"}</td></tr>
            </tbody>
          </table>
          <div>
            <div className="dim small">By value (reference)</div>
            <table className="kvt small">
              <tbody>
                {Object.entries(x.value_bands).map(([k, n]) => <tr key={k}><td>{k}</td><td>{n}</td></tr>)}
              </tbody>
            </table>
            <div className="dim small" style={{ marginTop: 8 }}>By set (reference value)</div>
            <table className="kvt small">
              <tbody>
                {x.by_set.slice(0, 6).map((s) => <tr key={s.set}><td>{s.set}</td><td>{s.cards} · {money(s.reference_value)}</td></tr>)}
              </tbody>
            </table>
            <div className="dim small" style={{ marginTop: 8 }}>By batch (reference value)</div>
            <table className="kvt small">
              <tbody>
                {x.by_batch.slice(-6).map((b) => <tr key={String(b.batch)}><td>{b.batch ?? "none"}</td><td>{b.cards} · {money(b.reference_value)}{b.held ? <span className="dim"> · {b.held} held</span> : null}</td></tr>)}
              </tbody>
            </table>
            {x.review_speculative.cards > 0 && (
              <div className="dim small" style={{ marginTop: 8 }} title={x.review_speculative.note}>
                Review only: {x.review_speculative.cards} unresolved cards, {money(x.review_speculative.min_usd)} to {money(x.review_speculative.max_usd)} if confirmed
              </div>
            )}
          </div>
        </div>
      )}
      {x && <div className="dim small">{x.notes.reference}. {x.notes.realizable}. {x.notes.ebay}.</div>}
    </section>
  );
}

function ScannerPanel() {
  const [status, setStatus] = useState<string>("not checked (checking contacts the scanner PC)");
  const [sheets, setSheets] = useState("");
  const [msg, setMsg] = useState("");
  const guard = async (f: () => Promise<string>) => {
    try {
      setMsg(await f());
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  return (
    <section className="box">
      <h4>Scanner</h4>
      <div className="small">Status: {status}</div>
      <div className="row wrap">
        <button className="btn sm ghost" onClick={() => guard(async () => {
          const s = await ops.scannerStatus();
          setStatus(s.available ? `connected${s.device ? `: ${s.device}` : ""}${s.ready ? ", ready" : ""}` : `not connected${s.error ? ` (${s.error})` : ""}`);
          return "";
        })}>Check scanner</button>
        <input className="sm-in" placeholder="sheets" value={sheets} onChange={(e) => setSheets(e.target.value.replace(/[^0-9]/g, ""))}
          title="Number of cards in the feeder, if counted (helps detect skipped sheets)" />
        <button className="btn sm" onClick={() => guard(async () => {
          const r = await ops.startScan(sheets ? parseInt(sheets, 10) : null);
          return `Scan started${r.batch_id ? `: ${r.batch_id}` : ""}. Sol fetches it automatically when it finishes.`;
        })}>Start scan (600 DPI duplex)</button>
        <button className="btn sm ghost" onClick={() => guard(async () => { await ops.cancelScan(); return "Cancel requested"; })}>Cancel</button>
        <button className="btn sm ghost" onClick={() => guard(async () => { await ops.transferNow(); return "Fetching finished scans now"; })}>Fetch now</button>
      </div>
      {msg && <div className="toast-inline small">{msg}</div>}
    </section>
  );
}

function OpsMetricsPanel() {
  const m = useQuery({ queryKey: ["opsmetrics"], queryFn: ops.metrics, refetchInterval: 30_000 });
  const x = m.data;
  const p = (v: number | null | undefined) => (v === null || v === undefined ? "-" : `${v}%`);
  return (
    <section className="box">
      <h4>Human effort (primary metrics)</h4>
      {!x ? <div className="dim small">Loading…</div> : (
        <table className="kvt small">
          <tbody>
            <tr><td>Human minutes per 100 cards</td><td>
              {x.human_minutes_per_100_cards.measured !== null
                ? <>{x.human_minutes_per_100_cards.measured} <span className="dim">measured on {x.human_minutes_per_100_cards.measured_on_cards} cards</span></>
                : <span className="dim">no measured review time yet</span>}
              {" · "}<span title={x.human_minutes_per_100_cards.estimate_basis}>{x.human_minutes_per_100_cards.estimated_remaining ?? "-"} <span className="dim">estimated for open questions</span></span>
            </td></tr>
            <tr><td>Identification intervention</td><td>{p(x.identification_intervention_pct)}</td></tr>
            <tr><td>Finish intervention</td><td>{p(x.finish_intervention_pct)}</td></tr>
            <tr><td>Condition intervention</td><td>{p(x.condition_intervention_pct)}</td></tr>
            <tr><td>Draft-ready</td><td>{p(x.draft_ready_pct)}</td></tr>
            <tr><td>Recommended for bulk</td><td>{p(x.bulk_recommended_pct)}</td></tr>
            <tr><td>Incorrect automatic acceptances</td><td>{x.incorrect_automatic_acceptances} <span className="dim">(found when you changed an automatic match)</span></td></tr>
            <tr><td>Recovered after interruptions</td><td>{x.cards_recovered_after_interruptions} jobs retried successfully · {x.failed_jobs} failed</td></tr>
            <tr><td>Manual actions per batch</td><td>{Object.entries(x.manual_actions_per_batch).map(([k, v]) => `${k.slice(-6)}: ${v}`).join(", ") || "none yet"}</td></tr>
          </tbody>
        </table>
      )}
      <div className="dim small">Processing time is a secondary metric (Local AI panel).</div>
    </section>
  );
}

function Pill({ ok, label, detail }: { ok: boolean | null; label: string; detail: string }) {
  return (
    <span className="pill">
      <span className={`dot ${ok === null ? "idle" : ok ? "ok" : "err"}`} />
      <b>{label}</b> <span className="dim">{detail}</span>
    </span>
  );
}

function Stat({ n, label, sub, onClick, accent, warn }: {
  n: number;
  label: string;
  sub?: string;
  onClick?: () => void;
  accent?: boolean;
  warn?: boolean;
}) {
  return (
    <div className={`stat ${onClick ? "click" : ""} ${accent ? "accent" : ""} ${warn ? "warn" : ""}`} onClick={onClick}>
      <div className="stat-n">{n ?? 0}</div>
      <div className="stat-l">{label}</div>
      {sub && <div className="stat-s">{sub}</div>}
    </div>
  );
}
