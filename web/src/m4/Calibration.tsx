// Milestone 10 calibration workspace: human-verified centering references (made with V in the
// centering inspector), the automatic result against each, a re-run of the current detector
// (nothing written to cards), and private export / import. Development references may tune the
// detector; validation references only report on it.
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CAL_REASONS, axisLabel, grading } from "./gradingApi";
import type { CalRow, CalSummary } from "./gradingApi";
import { CenteringInspector } from "./CenteringInspector";

const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${Math.round(v * 100)}%`);
const pts = (v: number | null | undefined) => (v == null ? "n/a" : v.toFixed(2));

function Summary({ title, s }: { title: string; s?: CalSummary }) {
  if (!s) return null;
  return (
    <div className="box">
      <b>{title}</b>
      <div className="small">
        {s.measured} of {s.reference_axes} reference axes measured automatically ({pct(s.coverage)}) · error mean {pts(s.mean_error)},
        p95 {pts(s.p95_error)}, max {pts(s.max_error)} points · outside the stated uncertainty{" "}
        <span className={s.outside_uncertainty ? "err-t" : ""}>{s.outside_uncertainty}</span>
      </div>
    </div>
  );
}

export function CalibrationView() {
  const qc = useQueryClient();
  const [split, setSplit] = useState("");
  const [rerun, setRerun] = useState<{ rows: CalRow[]; summary: Record<string, CalSummary>; version: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [inspect, setInspect] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const refs = useQuery({ queryKey: ["calibration", split], queryFn: () => grading.references(split || undefined) });
  const data = rerun ?? refs.data;
  const rows = (rerun?.rows ?? refs.data?.rows ?? []).filter((r) => !split || r.split === split);

  const doRerun = async () => {
    setBusy(true);
    try {
      const r = await grading.rerun(split || undefined);
      setRerun(r);
      setMsg(`re-ran ${r.version} on ${r.rows.length} reference sides; card measurements unchanged`);
    } catch (e) {
      setMsg(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const doImport = async (f: File) => {
    try {
      const r = await grading.importRefs(JSON.parse(await f.text()));
      setMsg(`imported ${r.stored}; not matched to a scan: ${r.unmatched.length}`);
      setRerun(null);
      qc.invalidateQueries({ queryKey: ["calibration"] });
    } catch (e) {
      setMsg(`import failed: ${(e as Error).message}`);
    }
  };

  return (
    <div className="gr cal">
      <section className="box">
        <div className="row">
          <b>Centering calibration</b>
          <div className="seg">
            {["", "development", "validation"].map((s) => (
              <button key={s} className={split === s ? "on" : ""} onClick={() => { setSplit(s); setRerun(null); }}>{s || "All"}</button>
            ))}
          </div>
          <button className="btn sm" disabled={busy} onClick={doRerun}>{busy ? "Re-running…" : "Re-run current detector"}</button>
          <a className="btn sm ghost" href="/api/calibration/export" download="centering-references.json">Export (private JSON)</a>
          <button className="btn sm ghost" onClick={() => file.current?.click()}>Import</button>
          <input ref={file} type="file" accept="application/json" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void doImport(f); e.target.value = ""; }} />
          <span className="dim small">{msg}</span>
        </div>
        <div className="dim small">
          Make references in the centering inspector: correct the guides, then <kbd>V</kbd> (reason required). Splits are per physical card:
          front, back and rescans of one card share one (catalog product by default; name a group when identity is uncertain). Tune only on
          development references; validation references are for reporting. {rerun ? `Showing a fresh re-run (${rerun.version}).` :
            `Showing each card's stored automatic measurement (detector now ${refs.data?.version ?? ""}).`}
        </div>
        <div className="cal-sum">
          <Summary title="Development" s={data?.summary?.development} />
          <Summary title="Validation (held out)" s={data?.summary?.validation} />
        </div>
      </section>
      <section className="box">
        <div className="table-wrap">
          <table className="grid cal-tab">
            <thead>
              <tr><th>Card</th><th>Side</th><th>Split</th><th>Physical card</th><th>Why verified</th><th>Axis</th><th>Reference</th><th>Automatic</th><th>Error</th><th></th></tr>
            </thead>
            <tbody>
              {rows.flatMap((r) => {
                const axes = Object.entries(r.compare);
                if (!axes.length) {
                  return [<tr key={`${r.card_id}${r.side}`}><td>{r.name ?? r.card_id}</td><td>{r.side}</td><td>{r.split}</td>
                    <td className="small mono">{r.group}</td><td colSpan={6} className="err-t small">{r.error ?? "no measured reference axis"}</td></tr>];
                }
                return axes.map(([k, c], i) => (
                  <tr key={`${r.card_id}${r.side}${k}`}>
                    <td>{i === 0 ? <><div>{r.name ?? "unidentified"}</div><div className="dim small mono">{r.sku ?? r.card_id}</div></> : null}</td>
                    <td>{i === 0 ? r.side : ""}</td>
                    <td className="small">{i === 0 ? r.split : ""}</td>
                    <td className="small mono" title={r.group_source}>{i === 0 ? r.group : ""}</td>
                    <td className="small">{i === 0 ? (CAL_REASONS[r.reason] ?? r.reason) + (r.note ? ` (${r.note})` : "") : ""}</td>
                    <td>{axisLabel(k)}</td>
                    <td className="mono">{c.reference}</td>
                    <td className="mono small">{c.auto ? `${c.auto} ±${(c.auto_unc ?? 0).toFixed(1)}` : <span className="dim" title={c.auto_why}>abstained</span>}</td>
                    <td className={`mono ${c.within === false ? "bad" : ""}`}>{c.error != null ? c.error.toFixed(2) : ""}{c.within === false ? " outside" : ""}</td>
                    <td>{i === 0 ? <button className="link" onClick={() => setInspect(r.card_id)}>inspect</button> : null}</td>
                  </tr>
                ));
              })}
              {!rows.length && <tr><td colSpan={10} className="empty">{refs.isLoading ? "Loading…" : "No references yet"}</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
      {inspect && <CenteringInspector cardId={inspect} onClose={() => { setInspect(null); setRerun(null); qc.invalidateQueries({ queryKey: ["calibration"] }); }} />}
    </div>
  );
}
