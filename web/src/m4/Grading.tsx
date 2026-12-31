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
const DECISION_KEYS: Record<string, string> = { a: "set_aside", w: "sell_raw", t: "review_later" };

export function GradingView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const qc = useQueryClient();
  const [cls, setCls] = useState<string>("");
  const [decision, setDecision] = useState<string>("");
  const [sort, setSort] = useState("class");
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
  const list = useQuery({ queryKey: ["grading", cls, decision, sort, term], queryFn: () => grading.candidates({ cls, decision, sort, q: term }) });
  const items = list.data?.items ?? [];
  const sel = items.find((i) => i.id === selId) ?? items[0] ?? null;
  const refresh = () => qc.invalidateQueries({ queryKey: ["grading"] });

  const decide = async (c: Candidate, action: string | null) => {
    try {
      await grading.decide(c.id, action);
      setMsg(action ? `${c.sku || c.id}: ${list.data?.decisions[action]}` : `${c.sku || c.id}: released`);
      refresh();
    } catch (e) {
      setMsg(String((e as Error).message));
    }
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (inspect || isTyping(e) || e.metaKey || e.ctrlKey) return;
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
      } else if (sel && DECISION_KEYS[k]) {
        e.preventDefault();
        decide(sel, DECISION_KEYS[k]);
      } else if (sel && k === "u") {
        e.preventDefault();
        decide(sel, null);
      } else if (sel && k === "Enter") {
        onOpenCard(sel.id);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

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
            {Object.entries(list.data?.decisions ?? {}).map(([k, v]) => <option key={k} value={k}>{v} ({dcounts[k] ?? 0})</option>)}
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="class">Sort: class, then value</option>
            <option value="value">Sort: raw value</option>
            <option value="centering">Sort: best centering</option>
            <option value="sku">Sort: SKU</option>
          </select>
          <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter: SKU, name, set or number" />
          <button className="btn sm ghost" onClick={async () => { const r = await grading.measureAll(); setMsg(`${r.queued} cards queued for centering and corner/edge measurement`); }}>
            Measure unmeasured cards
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
                  <td>{c.target.verdict ? <span className={`vd ${c.target.verdict}`}>{VERDICT_LABEL[c.target.verdict]}</span> : "n/a"}</td>
                  <td className="small">{condText(c)}</td>
                  <td><span className={`cls ${c.class}`}>{c.label.replace(" candidate", "")}</span></td>
                  <td className="small">{c.decision ? list.data?.decisions[c.decision.action] : ""}</td>
                </tr>
              ))}
              {!items.length && (
                <tr><td colSpan={10} className="empty">{list.isLoading ? "Loading…" : "No cards match"}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      {sel && <Detail c={sel} onInspect={() => setInspect(sel.id)} onDecide={(a) => decide(sel, a)} onOpen={() => onOpenCard(sel.id)} centeringKey={keys.centering} />}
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

function Detail({ c, onInspect, onDecide, onOpen, centeringKey }: {
  c: Candidate; onInspect: () => void; onDecide: (a: string | null) => void; onOpen: () => void; centeringKey: string;
}) {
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
      <div className="row">
        <button className="btn sm" onClick={onInspect}>Centering inspector <kbd>{keyLabel(centeringKey)}</kbd></button>
        <button className="btn sm ghost" onClick={onOpen}>Card details <kbd>Enter</kbd></button>
      </div>
      <h4>Decision</h4>
      <div className="row">
        <button className={`btn sm ${c.decision?.action === "set_aside" ? "" : "ghost"}`} onClick={() => onDecide("set_aside")}>Set aside for grading <kbd>A</kbd></button>
        <button className={`btn sm ${c.decision?.action === "sell_raw" ? "" : "ghost"}`} onClick={() => onDecide("sell_raw")}>Sell raw <kbd>W</kbd></button>
        <button className={`btn sm ${c.decision?.action === "review_later" ? "" : "ghost"}`} onClick={() => onDecide("review_later")}>Review later <kbd>T</kbd></button>
        {c.decision && <button className="btn sm ghost" onClick={() => onDecide(null)}>Release <kbd>U</kbd></button>}
      </div>
      {c.decision?.action === "set_aside" && <div className="warn-t small">Reserved for grading: this card cannot be approved or published on eBay until released.</div>}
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
