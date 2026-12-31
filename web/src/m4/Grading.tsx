// Grading Candidates: every identified card with its grading candidate class and the reasons,
// centering against the selected grading standard, condition findings, confidence, the
// set aside / sell raw / review later decision and the profitability calculator.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { imageUrl, money } from "./api";
import { CenteringInspector } from "./CenteringInspector";
import { VERDICT_LABEL, axisLabel, grading } from "./gradingApi";
import type { Candidate, CandidateSide, Finance } from "./gradingApi";
import { isTyping, keyLabel, loadKeys } from "./keys";

const CLASS_ORDER = ["strong", "borderline", "unlikely", "insufficient"] as const;
type Act = "reserve" | "sell_raw" | "review_later" | "release" | "clear";
const ACTION_KEYS: Record<string, Act> = { a: "reserve", w: "sell_raw", t: "review_later", u: "release" };
interface Pending { id: string; act: "release" | "sell_raw" }

export function GradingView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const qc = useQueryClient();
  const [cls, setCls] = useState<string>("");
  const [decision, setDecision] = useState<string>("");
  const [sort, setSort] = useState("class");
  const [complete, setComplete] = useState<string>("");
  const [conf, setConf] = useState<string>("");
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [selId, setSelId] = useState<string | null>(null);
  const [inspect, setInspect] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const keys = useMemo(loadKeys, []);
  useEffect(() => {
    const t = window.setTimeout(() => setTerm(text), 200);
    return () => window.clearTimeout(t);
  }, [text]);
  const list = useQuery({ queryKey: ["grading", cls, decision, sort, term, complete, conf],
    queryFn: () => grading.candidates({ cls, decision, sort, q: term, completeness: complete, confidence: conf }) });
  const items = list.data?.items ?? [];
  const sel = items.find((i) => i.id === selId) ?? items[0] ?? null;
  const refresh = () => qc.invalidateQueries({ queryKey: ["grading"] });

  const [pending, setPending] = useState<Pending | null>(null);
  // Release and "sell raw" on a reserved card need an explicit confirmation (Enter or the
  // button); the server refuses them without it as well.
  const act = async (c: Candidate, a: Act, confirmed = false) => {
    const who = c.sku || c.id;
    try {
      if (a === "reserve") {
        if (c.reservation) return setMsg(`${who}: already reserved for grading`);
        await grading.reserve(c.id);
        setMsg(`${who}: reserved for grading (blocked from eBay until released)`);
      } else if (a === "review_later") {
        await grading.decide(c.id, "review_later");
        setMsg(`${who}: review later${c.reservation ? " (still reserved for grading)" : ""}`);
      } else if (a === "clear") {
        await grading.decide(c.id, null);
        setMsg(`${who}: decision cleared${c.reservation ? " (still reserved for grading)" : ""}`);
      } else if (a === "sell_raw") {
        if (c.reservation && !confirmed) return setPending({ id: c.id, act: "sell_raw" });
        await grading.decide(c.id, "sell_raw", { releaseReservation: !!c.reservation, confirm: confirmed });
        setMsg(`${who}: sell raw${c.reservation ? " (reservation released)" : ""}`);
      } else if (a === "release") {
        if (!c.reservation) return setMsg(`${who}: not reserved`);
        if (!confirmed) return setPending({ id: c.id, act: "release" });
        await grading.release(c.id);
        setMsg(`${who}: reservation released`);
      }
      setPending(null);
      refresh();
    } catch (e) {
      setMsg(String((e as Error).message));
    }
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (inspect || isTyping(e) || e.metaKey || e.ctrlKey) return;
      if (pending) {                     // a confirmation is open: only Enter or Esc
        e.preventDefault();
        const c = items.find((x) => x.id === pending.id);
        if (e.key === "Enter" && c) act(c, pending.act, true);
        else if (e.key === "Escape") { setPending(null); setMsg("cancelled"); }
        return;
      }
      const i = sel ? items.findIndex((x) => x.id === sel.id) : -1;
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if (k === "ArrowDown" || k === "j") {
        e.preventDefault();
        setSelId(items[Math.min(items.length - 1, i + 1)]?.id ?? null);
      } else if (k === "ArrowUp" || k === "k") {
        e.preventDefault();
        setSelId(items[Math.max(0, i - 1)]?.id ?? null);
      } else if (sel && k === keys.centering) {
        e.preventDefault();
        setInspect(sel.id);
      } else if (sel && ACTION_KEYS[k]) {
        e.preventDefault();
        act(sel, ACTION_KEYS[k]);
      } else if (k === "n") {
        e.preventDefault();
        inspectNext();
      } else if (sel && k === "Enter") {
        onOpenCard(sel.id);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  // one-click review: the next card (after the selected one) whose centering needs a person,
  // opened in the inspector; any next card when every one is complete
  function inspectNext() {
    if (!items.length) return;
    const i = sel ? items.findIndex((x) => x.id === sel.id) : -1;
    const order = [...items.slice(i + 1), ...items.slice(0, i + 1)];
    const next = order.find((x) => x.needs?.length) ?? order[0];
    setSelId(next.id);
    setInspect(next.id);
  }

  const counts = list.data?.counts ?? {};
  const dcounts = list.data?.decision_counts ?? {};
  const st = list.data?.settings;
  return (
    <div className="gr">
      <section className="box gr-list">
        <div className="row">
          <div className="seg">
            <button className={cls === "" ? "on" : ""} onClick={() => setCls("")}>All {Object.values(counts).reduce((a, b) => a + b, 0)}</button>
            {CLASS_ORDER.map((c) => (
              <button key={c} className={cls === c ? "on" : ""} onClick={() => setCls(c)}>
                <span className={`cls-dot ${c}`} /> {list.data?.classes[c]?.replace(" candidate", "") ?? c} {counts[c] ?? 0}
              </button>
            ))}
          </div>
          <select value={decision} onChange={(e) => setDecision(e.target.value)}>
            <option value="">Any decision</option>
            <option value="none">No decision yet</option>
            <option value="set_aside">Reserved for grading ({dcounts.set_aside ?? 0})</option>
            <option value="sell_raw">Sell raw ({dcounts.sell_raw ?? 0})</option>
            <option value="review_later">Review later ({dcounts.review_later ?? 0})</option>
          </select>
          <select value={complete} onChange={(e) => setComplete(e.target.value)} aria-label="measurement completeness">
            <option value="">Any measurement</option>
            <option value="needs">Needs a person</option>
            <option value="complete">All axes measured ({list.data?.completeness_counts?.complete ?? 0})</option>
            <option value="partial">Partly measured ({list.data?.completeness_counts?.partial ?? 0})</option>
            <option value="none">Nothing measured ({list.data?.completeness_counts?.none ?? 0})</option>
          </select>
          <select value={conf} onChange={(e) => setConf(e.target.value)} aria-label="minimum confidence">
            <option value="">Any confidence</option>
            <option value="high">Confidence high or manual</option>
            <option value="medium">Medium or better</option>
            <option value="low">Low or better</option>
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="class">Sort: class, then value</option>
            <option value="value">Sort: raw value</option>
            <option value="centering">Sort: best centering</option>
            <option value="sku">Sort: SKU</option>
          </select>
          <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter: SKU, name, set or number" />
          <button className="btn sm" onClick={inspectNext} title="Open the next card whose centering needs a person">Inspect next <kbd>N</kbd></button>
          <button className="btn sm ghost" onClick={async () => { const r = await grading.measureAll(); setMsg(`${r.queued} cards queued (${r.unmeasured} unmeasured, ${r.outdated} from an older version than ${r.version})`); }}>
            Measure unmeasured or outdated
          </button>
        </div>
        <div className="dim small">
          Target {st?.company} {st?.target_grade} centering · value threshold {money(list.data?.threshold_usd)} (Settings, Review priorities) · {msg}
        </div>
        <div className="table-wrap">
          <table className="grid gr-table">
            <thead>
              <tr>
                <th></th>
                <th>SKU</th>
                <th>Card</th>
                <th className="num">Raw</th>
                <th>Front</th>
                <th>Back</th>
                <th title="axes measured of those needed; the rest need a person">Measured</th>
                <th>{st?.company} {st?.target_grade}</th>
                <th>Condition</th>
                <th>Class</th>
                <th>Decision</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => (
                <tr key={c.id} className={sel?.id === c.id ? "sel" : ""} onClick={() => setSelId(c.id)} onDoubleClick={() => setInspect(c.id)}>
                  <td><img className="gr-thumb" src={imageUrl(c.id, "front", false, "thumb")} alt="" loading="lazy" /></td>
                  <td className="mono">{c.sku}</td>
                  <td>
                    <div>{c.name ?? "unidentified"}</div>
                    <div className="dim small">{c.set} {c.number} {c.printing ? `· ${c.printing}` : ""}</div>
                  </td>
                  <td className="num">{money(c.market)}</td>
                  <td><CenText s={c.centering.front} /></td>
                  <td><CenText s={c.centering.back} /></td>
                  <td className="small" title={(c.needs || []).map((n) => `${n.side} ${axisLabel(n.axis)}: ${n.why}`).join("\n")}>
                    <span className={c.needs?.length ? "gr-needs" : ""}>{c.axes_measured}/{c.axes_total}</span>
                    {c.needs?.length ? <span className="dim"> needs you</span> : null}
                  </td>
                  <td>{c.target.verdict ? <span className={`vd ${c.target.verdict}`}>{VERDICT_LABEL[c.target.verdict]}</span> : "n/a"}</td>
                  <td className="small">{condText(c)}</td>
                  <td><span className={`cls ${c.class}`}>{c.label.replace(" candidate", "")}</span></td>
                  <td className="small">
                    {c.reservation && <span className="tag warn">reserved</span>} {c.decision ? list.data?.decisions[c.decision.action] : ""}
                  </td>
                </tr>
              ))}
              {!items.length && (
                <tr><td colSpan={11} className="empty">{list.isLoading ? "Loading…" : "No cards match"}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      {sel && <Detail c={sel} onInspect={() => setInspect(sel.id)} onAct={(a, ok) => act(sel, a, ok)} onOpen={() => onOpenCard(sel.id)}
        centeringKey={keys.centering} pending={pending?.id === sel.id ? pending.act : null} onCancel={() => setPending(null)} />}
      {inspect && (
        <CenteringInspector cardId={inspect} title={items.find((i) => i.id === inspect)?.name ?? undefined}
          onClose={() => { setInspect(null); refresh(); }} />
      )}
    </div>
  );
}

function CenText({ s }: { s: CandidateSide }) {
  const ax = Object.entries(s.axes || {});
  if (!ax.length) return <span className="dim small">{s.status === "abstained" ? "abstained" : "not measured"}</span>;
  return (
    <span className="mono small">
      {ax.map(([k, a]) => (
        <span key={k} className="cen" title={a.why || ""}>
          {axisLabel(k)} {a.status === "measured" ? `${a.ratio} ±${(a.uncertainty_pts ?? 0).toFixed(1)}` : "n/a"}
        </span>
      ))}
      {s.source === "manual" && <span className="tag warn">manual</span>}
      {s.confidence && s.source !== "manual" && <span className="dim"> {s.confidence}</span>}
    </span>
  );
}

function condText(c: Candidate) {
  const bad = c.checks.filter((k) => ["corners and edges", "surface", "condition", "condition suggestion", "corners", "edges"].includes(k.name) && k.status !== "ok");
  if (!c.condition_source) return <span className="dim">not measured</span>;
  if (!bad.length) return <span className="ok-t">no wear measured</span>;
  return <span className={bad.some((b) => b.status === "fail") ? "err-t" : "warn-t"}>{bad[0].detail.slice(0, 60)}</span>;
}

function Detail({ c, onInspect, onAct, onOpen, centeringKey, pending, onCancel }: {
  c: Candidate; onInspect: () => void; onAct: (a: Act, confirmed?: boolean) => void; onOpen: () => void; centeringKey: string;
  pending: "release" | "sell_raw" | null; onCancel: () => void;
}) {
  const hist = useQuery({ queryKey: ["ghist", c.id, c.reservation?.reserved_at, c.decision?.at], queryFn: () => grading.history(c.id) });
  return (
    <aside className="box gr-detail">
      <div className="row">
        <img className="gr-big" src={imageUrl(c.id, "front", false, "thumb")} alt="" />
        <div className="grow">
          <h3>{c.name ?? "unidentified"}</h3>
          <div className="dim small">{c.set} {c.number} · <span className="mono">{c.sku}</span> · box {c.box ?? "n/a"} row {c.row ?? "n/a"} pos {c.position ?? "n/a"}</div>
          <div className={`cls big ${c.class}`}>{c.label}</div>
        </div>
      </div>
      <ul className="gr-reasons">
        {c.reasons.map((r, i) => <li key={i}>{r}</li>)}
      </ul>
      {c.needs?.length > 0 && (
        <div className="small">
          <b className="gr-needs">Centering needs you</b> ({c.axes_measured} of {c.axes_total} axes measured automatically)
          <ul className="gr-reasons">{c.needs.map((n, k) => <li key={k}>{n.side} {axisLabel(n.axis)}: {n.why}</li>)}</ul>
        </div>
      )}
      <div className="row">
        <button className="btn sm" onClick={onInspect}>Centering inspector <kbd>{keyLabel(centeringKey)}</kbd></button>
        <button className="btn sm ghost" onClick={onOpen}>Card details <kbd>Enter</kbd></button>
      </div>
      <h4>Grading reservation</h4>
      {c.reservation ? (
        <div className="gr-res">
          <span className="warn-t small">Reserved for grading since {new Date(c.reservation.reserved_at * 1000).toLocaleString()}: it cannot be approved or published on eBay until released. Review later keeps the reservation.</span>
          <button className="btn sm ghost" onClick={() => onAct("release")}>Release <kbd>U</kbd></button>
        </div>
      ) : (
        <div className="row"><button className="btn sm ghost" onClick={() => onAct("reserve")}>Set aside for grading <kbd>A</kbd></button></div>
      )}
      {pending && (
        <div className="gr-confirm" role="alertdialog">
          <b>{pending === "release" ? "Release the grading reservation?" : "This card is reserved for grading. Release the reservation and mark it sell raw?"}</b>
          <span className="dim small">The card can then be approved and listed on eBay. Recorded in the history.</span>
          <div className="row">
            <button className="btn sm" onClick={() => onAct(pending, true)}>{pending === "release" ? "Release" : "Release and sell raw"} <kbd>Enter</kbd></button>
            <button className="btn sm ghost" onClick={onCancel}>Cancel <kbd>Esc</kbd></button>
          </div>
        </div>
      )}
      <h4>Decision</h4>
      <div className="row">
        <button className={`btn sm ${c.decision?.action === "sell_raw" ? "" : "ghost"}`} onClick={() => onAct("sell_raw")}>Sell raw <kbd>W</kbd></button>
        <button className={`btn sm ${c.decision?.action === "review_later" ? "" : "ghost"}`} onClick={() => onAct("review_later")}>Review later <kbd>T</kbd></button>
        {c.decision && <button className="btn sm ghost" onClick={() => onAct("clear")}>Clear decision</button>}
      </div>
      {!!hist.data?.events.length && (
        <details className="small gr-hist">
          <summary>History ({hist.data.events.length})</summary>
          <ul>{hist.data.events.slice().reverse().map((e, i) => <li key={i}>{new Date(e.at * 1000).toLocaleString()}: {e.event.replace("decision:", "decision ").replace(/_/g, " ")}{e.note ? ` (${e.note})` : ""}</li>)}</ul>
        </details>
      )}
      <h4>Evidence</h4>
      <table className="gr-checks">
        <tbody>
          {c.checks.map((k, i) => (
            <tr key={i}><td><span className={`ck ${k.status}`}>{k.status === "ok" ? "✓" : k.status === "missing" ? "?" : k.status === "warn" ? "!" : "✕"}</span></td><td>{k.name}</td><td className="small">{k.detail}</td></tr>
          ))}
        </tbody>
      </table>
      <Calculator id={c.id} />
      <p className="dim small">Centering within tolerance is required for a grade, never a guarantee of one. Flatbed scans do not show surface scratches or dents on glossy and holo areas: inspect under angled light before submitting.</p>
    </aside>
  );
}

function Calculator({ id }: { id: string }) {
  const qc = useQueryClient();
  const f = useQuery({ queryKey: ["gfin", id], queryFn: () => grading.finance(id) });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const seq = useRef(0);
  useEffect(() => setDraft({}), [id]);
  if (!f.data) return null;
  const inp = f.data.inputs;
  const val = (k: string, v: number | null | undefined) => (k in draft ? draft[k] : v == null ? "" : String(v));
  const save = async () => {
    const num = (k: string) => (draft[k] === undefined ? undefined : draft[k] === "" ? null : Number(draft[k]));
    const body: Record<string, unknown> = { graded: {} };
    for (const k of ["raw_value", "grading_fee", "shipping_insurance", "marketplace_fee_pct", "marketplace_fixed_fee"]) {
      const v = num(k);
      body[k] = v === undefined ? (inp as unknown as Record<string, unknown>)[k] : v;
    }
    for (const g of ["10", "9", "8"]) {
      const v = num(`g${g}`);
      (body.graded as Record<string, unknown>)[g] = v === undefined ? inp.graded[g] : v;
    }
    // a field typed while this save is in flight stays a draft: only what was sent is cleared,
    // and a response older than a later save is ignored (fast entry lost values before)
    const sent = { ...draft };
    const mine = ++seq.current;
    const r: Finance = await grading.saveFinance(id, body);
    if (mine !== seq.current) return;
    qc.setQueryData(["gfin", id], r);
    setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k, v]) => sent[k] !== v)));
  };
  const field = (k: string, label: string, v: number | null | undefined, hint?: string) => (
    <label className="gr-field">
      <span>{label}</span>
      <input inputMode="decimal" value={val(k, v)} placeholder={hint || "enter"} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} onBlur={save}
        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
    </label>
  );
  const r = f.data.result;
  return (
    <div className="gr-calc">
      <h4>Grading profitability (optional)</h4>
      <div className="gr-fields">
        {field("raw_value", "Raw value $", inp.raw_value)}
        {field("grading_fee", "Grading fee $", inp.grading_fee)}
        {field("shipping_insurance", "Shipping + insurance $", inp.shipping_insurance)}
        {field("marketplace_fee_pct", "Marketplace fee %", inp.marketplace_fee_pct)}
        {field("marketplace_fixed_fee", "Per-order fee $", inp.marketplace_fixed_fee)}
        {field("g10", "PSA 10 sale $", inp.graded["10"])}
        {field("g9", "PSA 9 sale $", inp.graded["9"])}
        {field("g8", "PSA 8 sale $", inp.graded["8"])}
      </div>
      <table className="grid small">
        <thead><tr><th></th><th className="num">Sale</th><th className="num">Net</th><th className="num">vs raw</th></tr></thead>
        <tbody>
          <tr><td>Raw</td><td className="num">{money(inp.raw_value)}</td><td className="num">{money(r.raw_net)}</td><td></td></tr>
          {Object.entries(r.grades).sort((a, b) => Number(b[0]) - Number(a[0])).map(([g, x]) => (
            <tr key={g}>
              <td>PSA {g}</td>
              <td className="num">{money(x.price)}</td>
              <td className="num">{x.net == null ? <span className="dim">{x.why}</span> : money(x.net)}</td>
              <td className={`num ${x.profit_vs_raw != null && x.profit_vs_raw < 0 ? "err-t" : "ok-t"}`}>{money(x.profit_vs_raw, "")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="small">Break-even graded sale price: <b>{money(r.break_even_price)}</b>{r.missing.length ? <span className="dim"> (enter {r.missing.join(", ")})</span> : null}</div>
      <div className="dim small">Raw value: {f.data.sources.raw_value}; fee: {f.data.sources.marketplace_fee_pct}. {r.assumptions}.</div>
    </div>
  );
}
