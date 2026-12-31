// Centering inspector: front and back side by side from the 600 DPI originals, automatic
// guides with manual correction, synchronized zoom (up to 24x) and pan, loupe, inspection
// modes computed on Sol, edge and corner review, presets. Guides are 1 screen pixel at every
// zoom level and stop short of the corners; all measurements are shown outside the image.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as RPointerEvent } from "react";
import {
  CAL_REASONS, PAIRS, SIDE_NAMES, VERDICT_LABEL, axisLabel, centeringImage, grading, liveAxes, verdictOf,
} from "./gradingApi";
import type { Axis, CenteringData, Frac, Layout, SideMeasure, SideName } from "./gradingApi";
import { INSPECTOR_LABELS, isTyping, keyLabel, loadInspectorKeys, resolveIn } from "./keys";
import type { InspectorAction } from "./keys";

type Face = "front" | "back";
type GuideSet = "outer" | "inner";
interface Sel { set: GuideSet; side: SideName }
interface Guides { outer: Frac; inner: Frac; touched: string[]; detected: string[]; fromManual: boolean }
interface Need { face: Face; side: SideName; why: string }
interface View { z: number; cx: number; cy: number }
const MODES = ["normal", "gray", "edges", "sharpen"] as const;
type Mode = (typeof MODES)[number];
const MODE_LABEL: Record<Mode, string> = { normal: "Normal", gray: "Grayscale", edges: "Edges", sharpen: "Sharpened" };
const MAX_Z = 24;
const ORDER: Sel[] = [
  { set: "outer", side: "left" }, { set: "inner", side: "left" }, { set: "outer", side: "top" }, { set: "inner", side: "top" },
  { set: "outer", side: "right" }, { set: "inner", side: "right" }, { set: "outer", side: "bottom" }, { set: "inner", side: "bottom" },
];
const STOPS: { kind: "corner" | "edge"; name: string; label: string }[] = [
  { kind: "corner", name: "tl", label: "top-left corner" }, { kind: "corner", name: "tr", label: "top-right corner" },
  { kind: "corner", name: "br", label: "bottom-right corner" }, { kind: "corner", name: "bl", label: "bottom-left corner" },
  { kind: "edge", name: "top", label: "top edge" }, { kind: "edge", name: "right", label: "right edge" },
  { kind: "edge", name: "bottom", label: "bottom edge" }, { kind: "edge", name: "left", label: "left edge" },
];
interface Preset { name: string; mode: Mode; loupeMag: number; loupeSize: number; layout: Layout; zoom: number }
const PSTORE = "pcs.inspector.presets.v1";
const loadPresets = (): Preset[] => {
  try {
    return JSON.parse(localStorage.getItem(PSTORE) || "[]");
  } catch {
    return [];
  }
};
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const isV = (s: SideName) => s === "left" || s === "right";

// Edges that need a person: the edges of every axis the effective measurement did not measure
// (in layout order), with the reason the automatic measurement gave.
function needsOf(d: CenteringData | null, layout: Layout): Need[] {
  if (!d) return [];
  const out: Need[] = [];
  for (const face of ["front", "back"] as Face[]) {
    if (face === "back" && !d.has_back) continue;
    const eff = d.effective?.[face];
    for (const [a, b] of PAIRS[layout]) {
      const ax = eff?.axes?.[`${a}_${b}`];
      if (ax?.status === "measured") continue;
      for (const s of [a, b]) {
        const bd = eff?.borders?.[s];
        if (bd?.measured) continue;
        out.push({ face, side: s, why: bd?.why || ax?.why || eff?.why || "not measured" });
      }
    }
  }
  return out;
}

function initGuides(m: SideMeasure | null | undefined, auto: SideMeasure | null | undefined): Guides {
  const src = m && m.outer && Object.keys(m.outer).length ? m : auto;
  const outer: Frac = { ...(src?.outer || {}) };
  const inner: Frac = { ...(src?.inner || {}) };
  const detected = [...Object.keys(outer).map((k) => `outer.${k}`), ...Object.keys(inner).map((k) => `inner.${k}`)];
  const vp = auto?.view_px || [1000, 1400];
  const ppm = (auto?.dpi || 600) / 25.4;
  const dflt: Frac = { left: 0.06, right: 0.94, top: 0.05, bottom: 0.95 };
  for (const s of SIDE_NAMES) {
    if (outer[s] == null) outer[s] = dflt[s];
    if (inner[s] == null) {
      const inset = (3 * ppm) / (isV(s) ? vp[0] : vp[1]);          // placeholder 3 mm inside the edge
      inner[s] = (outer[s] as number) + (s === "left" || s === "top" ? inset : -inset);
    }
  }
  return { outer, inner, touched: [], detected, fromManual: src === m && !!m };
}

export function CenteringInspector({ cardId, onClose, title }: { cardId: string; onClose: () => void; title?: string }) {
  const [data, setData] = useState<CenteringData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [guides, setGuides] = useState<Record<Face, Guides> | null>(null);
  const [active, setActive] = useState<Face>("front");
  const [sel, setSel] = useState<Sel | null>(null);
  const [view, setView] = useState<View>({ z: 1, cx: 0.5, cy: 0.5 });
  const [mode, setMode] = useState<Mode>("normal");
  const [showGuides, setShowGuides] = useState(true);
  const [loupe, setLoupe] = useState(false);
  const [loupeMag, setLoupeMag] = useState(4);
  const [loupeSize, setLoupeSize] = useState(220);
  const [layout, setLayout] = useState<Layout>("standard");
  const [stop, setStop] = useState<number | null>(null);
  const [presets, setPresets] = useState<Preset[]>(loadPresets);
  const [presetName, setPresetName] = useState<string | null>(null);
  const [saved, setSaved] = useState<string>("");
  const [needIdx, setNeedIdx] = useState(-1);
  const [verifying, setVerifying] = useState<{ reason: string; note: string; group: string } | null>(null);
  const keys = useMemo(loadInspectorKeys, []);
  const saveTimer = useRef<number | null>(null);
  const guidesRef = useRef(guides);
  guidesRef.current = guides;

  const adopt = useCallback((d: CenteringData, reset: Face[] = ["front", "back"]) => {
    setData(d);
    setLayout(d.layout || "standard");
    setGuides((g) => {
      const out = { ...(g || {}) } as Record<Face, Guides>;
      for (const f of ["front", "back"] as Face[]) {
        if (reset.includes(f) || !out[f]) out[f] = initGuides(d.manual?.[f] || null, d.auto?.[f]);
      }
      return out;
    });
  }, []);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        let d = await grading.centering(cardId);
        if (!d.auto) d = await grading.measure(cardId);       // first look: measure now (about a second)
        if (live) adopt(d);
      } catch (e) {
        if (live) setErr(String((e as Error).message || e));
      }
    })();
    return () => {
      live = false;
    };
  }, [cardId, adopt]);

  const pendingSave = useRef<Face | null>(null);
  const saveNow = useCallback(async (face: Face) => {
      pendingSave.current = null;
      const g = guidesRef.current?.[face];
      if (!g) return;
      // only guides that were detected or that a person placed: placeholders are never measurements
      const keep = new Set([...g.detected, ...g.touched]);
      const pick = (set: GuideSet) =>
        Object.fromEntries(Object.entries(g[set]).filter(([k]) => keep.has(`${set}.${k}`))) as Frac;
      try {
        const d = await grading.saveManual(cardId, face, pick("outer"), pick("inner"), layout);
        setData(d);
        setSaved(`${face} guides saved ${new Date().toLocaleTimeString()}`);
      } catch (e) {
        setSaved(`not saved: ${(e as Error).message}`);
      }
  }, [cardId, layout]);
  const persist = useCallback((face: Face) => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    pendingSave.current = face;
    saveTimer.current = window.setTimeout(() => { void saveNow(face); }, 450);
  }, [saveNow]);

  const needs = useMemo(() => needsOf(data, layout), [data, layout]);
  const goNeed = useCallback((i: number) => {
    if (!needs.length) { setSaved("every axis is measured"); return; }
    const k = ((i % needs.length) + needs.length) % needs.length;
    const n = needs[k];
    const g = guidesRef.current?.[n.face];
    if (!g) return;
    const o = g.outer as Required<Frac>;
    const pos: Record<SideName, [number, number]> = {
      left: [o.left, (o.top + o.bottom) / 2], right: [o.right, (o.top + o.bottom) / 2],
      top: [(o.left + o.right) / 2, o.top], bottom: [(o.left + o.right) / 2, o.bottom],
    };
    const [cx, cy] = pos[n.side];
    setActive(n.face);
    setSel({ set: "inner", side: n.side });
    setStop(null);
    setView((v) => ({ z: Math.max(v.z, 8), cx, cy }));
    setNeedIdx(k);
    setSaved(`${n.face} ${n.side}: ${n.why}`);
  }, [needs]);

  const startVerify = useCallback(() => {
    const g = guidesRef.current?.[active];
    const hasManual = !!data?.manual?.[active]?.status || !!g?.touched.length;
    const autoAbstained = data?.auto?.[active]?.status === "abstained" ||
      Object.values(data?.auto?.[active]?.axes || {}).some((a) => a.status !== "measured");
    setVerifying({ reason: !hasManual ? "automatic_correct" : autoAbstained ? "automatic_abstained" : "other", note: "", group: "" });
  }, [active, data]);

  const submitVerify = useCallback(async () => {
    if (!verifying) return;
    try {
      if (pendingSave.current) {
        if (saveTimer.current) window.clearTimeout(saveTimer.current);
        await saveNow(pendingSave.current);
      }
      const r = await grading.verify(cardId, active, verifying.reason, verifying.note || undefined, undefined,
        verifying.group.trim() || undefined);
      setData(await grading.centering(cardId));
      setSaved(`${active} verified as a ${r.reference.split} reference (physical card group ${r.group.key})`);
      setVerifying(null);
    } catch (e) {
      setSaved(`not verified: ${(e as Error).message}`);
    }
  }, [verifying, cardId, active, saveNow]);

  const moveGuide = useCallback((face: Face, s: Sel, frac: number, save = false) => {
    setGuides((g) => {
      if (!g) return g;
      const cur = g[face];
      const t = `${s.set}.${s.side}`;
      return { ...g, [face]: { ...cur, [s.set]: { ...cur[s.set], [s.side]: clamp(frac, 0, 1) },
        touched: cur.touched.includes(t) ? cur.touched : [...cur.touched, t] } };
    });
    if (save) persist(face);
  }, [persist]);

  const runAuto = useCallback(async (face?: Face, lay?: Layout) => {
    setBusy(true);
    try {
      if (face) await grading.resetManual(cardId, face);
      const d = await grading.measure(cardId, lay || layout);
      adopt(d, face ? [face] : ["front", "back"]);
      setSaved(face ? `${face}: automatic detection again, manual guides cleared` : "measured");
    } catch (e) {
      setErr(String((e as Error).message || e));
    } finally {
      setBusy(false);
    }
  }, [cardId, layout, adopt]);

  const goStop = useCallback((i: number) => {
    const g = guidesRef.current?.[active];
    if (!g) return;
    const st = STOPS[(i + STOPS.length) % STOPS.length];
    const o = g.outer as Required<Frac>;
    const pos: Record<string, [number, number]> = {
      tl: [o.left, o.top], tr: [o.right, o.top], br: [o.right, o.bottom], bl: [o.left, o.bottom],
      top: [(o.left + o.right) / 2, o.top], bottom: [(o.left + o.right) / 2, o.bottom],
      left: [o.left, (o.top + o.bottom) / 2], right: [o.right, (o.top + o.bottom) / 2],
    };
    const [cx, cy] = pos[st.name];
    setView((v) => ({ z: Math.max(v.z, 8), cx, cy }));
    setStop((i + STOPS.length) % STOPS.length);
  }, [active]);

  // keyboard (capture phase: the views underneath never see keys while the inspector is open)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (verifying && (e.key === "Enter" || e.key === "Escape")) {   // verify form: from its fields too
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Enter") void submitVerify();
        else setVerifying(null);
        return;
      }
      if (isTyping(e)) {
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        e.stopPropagation();
        return;
      }
      e.stopPropagation();
      if (verifying) return;                 // the verify form is open: only Enter or Esc (above)
      if (e.key === "Escape") {
        e.preventDefault();
        if (stop != null) setStop(null);
        else if (sel) setSel(null);
        else onClose();
        return;
      }
      if (e.key.startsWith("Arrow")) {
        e.preventDefault();
        const g = guidesRef.current?.[active];
        const vp = data?.auto?.[active]?.view_px;
        if (sel && g && vp) {
          const vert = isV(sel.side);
          const dir = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
          if (vert !== (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;
          const px = e.shiftKey ? 10 : e.altKey ? 0.1 : 1;
          moveGuide(active, sel, (g[sel.set][sel.side] as number) + (dir * px) / (vert ? vp[0] : vp[1]), true);
        } else {
          const step = 0.1 / view.z;
          setView((v) => ({ ...v, cx: v.cx + (e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0),
            cy: v.cy + (e.key === "ArrowDown" ? step : e.key === "ArrowUp" ? -step : 0) }));
        }
        return;
      }
      const a = resolveIn<InspectorAction>(e, keys);
      if (!a) return;
      e.preventDefault();
      switch (a) {
        case "guides": setShowGuides((x) => !x); break;
        case "loupe": setLoupe((x) => !x); break;
        case "zoomIn": setView((v) => ({ ...v, z: clamp(v.z * 1.5, 1, MAX_Z) })); break;
        case "zoomOut": setView((v) => ({ ...v, z: clamp(v.z / 1.5, 1, MAX_Z) })); break;
        case "zoomFit": setView({ z: 1, cx: 0.5, cy: 0.5 }); setStop(null); break;
        case "outerSet": setSel((s) => ({ set: "outer", side: s?.side || "left" })); break;
        case "innerSet": setSel((s) => ({ set: "inner", side: s?.side || "left" })); break;
        case "nextGuide":
        case "prevGuide": {
          const i = sel ? ORDER.findIndex((o) => o.set === sel.set && o.side === sel.side) : -1;
          setSel(ORDER[(i + (a === "nextGuide" ? 1 : -1) + ORDER.length) % ORDER.length]);
          break;
        }
        case "switchSide": if (data?.has_back) setActive((f) => (f === "front" ? "back" : "front")); break;
        case "mode": setMode((m) => MODES[(MODES.indexOf(m) + 1) % MODES.length]); break;
        case "reviewNext": goStop(stop == null ? 0 : stop + 1); break;
        case "reviewPrev": goStop(stop == null ? STOPS.length - 1 : stop - 1); break;
        case "autoDetect": runAuto(active); break;
        case "nextUnmeasured": goNeed(e.shiftKey ? needIdx - 1 : needIdx + 1); break;
        case "verify": startVerify(); break;
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [keys, sel, active, data, view.z, stop, onClose, moveGuide, goStop, runAuto, goNeed, needIdx, startVerify, verifying, submitVerify]);

  const applyPreset = (p: Preset) => {
    setMode(p.mode);
    setLoupeMag(p.loupeMag);
    setLoupeSize(p.loupeSize);
    setView((v) => ({ ...v, z: p.zoom }));
    if (p.layout !== layout) {
      setLayout(p.layout);
      runAuto(undefined, p.layout);
    }
  };
  const savePreset = (name: string) => {
    const p: Preset = { name, mode, loupeMag, loupeSize, layout, zoom: Math.round(view.z * 10) / 10 };
    const next = [...presets.filter((x) => x.name !== name), p];
    setPresets(next);
    localStorage.setItem(PSTORE, JSON.stringify(next));
  };
  const dropPreset = (name: string) => {
    const next = presets.filter((x) => x.name !== name);
    setPresets(next);
    localStorage.setItem(PSTORE, JSON.stringify(next));
  };

  const faces: Face[] = data?.has_back ? ["front", "back"] : ["front"];
  const st = stop != null ? STOPS[stop] : null;
  return (
    <div className="ci" role="dialog" aria-label="Centering inspector">
      <header className="ci-bar">
        <b>Centering</b>
        <span className="mono dim">{data?.sku || cardId}</span>
        {title && <span className="dim">{title}</span>}
        <span className="ci-sep" />
        <div className="seg" title={keyLabel(keys.mode)}>
          {MODES.map((m) => (
            <button key={m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{MODE_LABEL[m]}</button>
          ))}
        </div>
        <button className={`chip ${showGuides ? "on" : ""}`} onClick={() => setShowGuides((x) => !x)}>Guides <kbd>{keyLabel(keys.guides)}</kbd></button>
        <button className={`chip ${loupe ? "on" : ""}`} onClick={() => setLoupe((x) => !x)}>Loupe <kbd>{keyLabel(keys.loupe)}</kbd></button>
        <select value={loupeMag} onChange={(e) => setLoupeMag(Number(e.target.value))} title="Loupe magnification">
          {[2, 3, 4, 6, 8].map((m) => <option key={m} value={m}>{m}x loupe</option>)}
        </select>
        <select value={layout} onChange={(e) => { const l = e.target.value as Layout; setLayout(l); runAuto(undefined, l); }} title="Card layout">
          <option value="standard">Standard (L/R, T/B)</option>
          <option value="ereader">e-Reader (L/B, T/R)</option>
        </select>
        <span className="mono small">zoom {view.z.toFixed(1)}x</span>
        <button className="chip" onClick={() => setView({ z: 1, cx: 0.5, cy: 0.5 })}>Fit <kbd>{keyLabel(keys.zoomFit)}</kbd></button>
        <button className={`chip ${stop != null ? "on" : ""}`} onClick={() => goStop(stop == null ? 0 : stop + 1)}>
          Corner/edge review <kbd>{keyLabel(keys.reviewNext)}</kbd>
        </button>
        <button className="chip" disabled={busy} onClick={() => runAuto(active)}>Auto {active} <kbd>{keyLabel(keys.autoDetect)}</kbd></button>
        <button className={`chip ${needs.length ? "warn" : ""}`} onClick={() => goNeed(needIdx + 1)} title="Jump to the next edge the automatic measurement did not measure">
          Needs you {needs.length} <kbd>{keyLabel(keys.nextUnmeasured)}</kbd>
        </button>
        <button className="chip" onClick={startVerify} title="Store this side's guides as a human-verified calibration reference">
          Verify {active} <kbd>{keyLabel(keys.verify)}</kbd>
        </button>
        <span className="spacer" />
        <button className="btn sm ghost" onClick={onClose}>Close <kbd>Esc</kbd></button>
      </header>
      <div className="ci-presets">
        <span className="dim small">Presets</span>
        {presets.map((p) => (
          <span key={p.name} className="pill">
            <button className="link" onClick={() => applyPreset(p)} title={`${MODE_LABEL[p.mode]}, ${p.loupeMag}x loupe, ${p.layout}, zoom ${p.zoom}x`}>{p.name}</button>
            <button className="link dim" onClick={() => dropPreset(p.name)} aria-label={`delete preset ${p.name}`}>×</button>
          </span>
        ))}
        {presetName == null ? (
          <button className="link" onClick={() => setPresetName("")}>+ save current view as preset</button>
        ) : (
          <form onSubmit={(e) => { e.preventDefault(); if (presetName.trim()) savePreset(presetName.trim()); setPresetName(null); }}>
            <input autoFocus value={presetName} onChange={(e) => setPresetName(e.target.value)} placeholder="preset name" size={14} />
          </form>
        )}
        <span className="spacer" />
        <span className="dim small">{saved}</span>
      </div>
      {verifying && (
        <form className="ci-verify" onSubmit={(e) => { e.preventDefault(); void submitVerify(); }}>
          <b>Verify {active} as a reference</b>
          <span className="dim small">
            {data?.manual?.[active]?.status || guides?.[active]?.touched.length ? "your guides" : "the automatic guides"} on the {active} become calibration data
          </span>
          <select autoFocus value={verifying.reason} onChange={(e) => setVerifying({ ...verifying, reason: e.target.value })} aria-label="reason">
            {Object.entries(CAL_REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input value={verifying.note} onChange={(e) => setVerifying({ ...verifying, note: e.target.value })} placeholder="note (optional)" size={28} aria-label="note" />
          <input value={verifying.group} onChange={(e) => setVerifying({ ...verifying, group: e.target.value })} size={22} aria-label="physical card group"
            placeholder="same physical card as (optional)" title="Name shared by every scan of one physical card when its identity is uncertain; front, back and rescans of one card always share a split" />
          <button className="btn sm" type="submit">Save reference <kbd>Enter</kbd></button>
          <button className="btn sm ghost" type="button" onClick={() => setVerifying(null)}>Cancel <kbd>Esc</kbd></button>
        </form>
      )}
      {needs.length > 0 && !verifying && (
        <div className="ci-needs small">
          <span className="warn-t">Needs you:</span>{" "}
          {needs.map((n, i) => (
            <button key={`${n.face}${n.side}`} className={`link ${i === needIdx ? "on" : ""}`} onClick={() => goNeed(i)} title={n.why}>
              {n.face} {n.side}
            </button>
          ))}
        </div>
      )}
      {err && <div className="empty err-t">{err}</div>}
      {!data || !guides ? (
        !err && <div className="empty big">Measuring…</div>
      ) : (
        <div className="ci-panels">
          {faces.map((f) => (
            <Panel key={f} face={f} data={data} guides={guides[f]} active={active === f} onActivate={() => setActive(f)}
              sel={active === f ? sel : null} onSelect={(s) => { setActive(f); setSel(s); }}
              view={view} setView={setView} mode={mode} showGuides={showGuides} loupe={loupe} loupeMag={loupeMag}
              loupeSize={loupeSize} layout={layout} moveGuide={moveGuide} commit={persist} stopLabel={st?.label} />
          ))}
        </div>
      )}
      {data && st && <StopReadout data={data} stop={st} />}
      <footer className="ci-keys dim small">
        <span><kbd>{keyLabel(keys.outerSet)}</kbd> outer · <kbd>{keyLabel(keys.innerSet)}</kbd> inner · <kbd>{keyLabel(keys.prevGuide)}</kbd>/<kbd>{keyLabel(keys.nextGuide)}</kbd> guide · arrows move 1 px (Shift 10, Alt 0.1) · <kbd>{keyLabel(keys.switchSide)}</kbd> front/back · wheel zoom · drag to pan · <kbd>{keyLabel(keys.zoomIn)}</kbd>/<kbd>{keyLabel(keys.zoomOut)}</kbd> zoom · <kbd>{keyLabel(keys.reviewPrev)}</kbd> previous stop</span>
        <span className="spacer" />
        <span>{INSPECTOR_LABELS.loupe}: <kbd>{keyLabel(keys.loupe)}</kbd></span>
      </footer>
    </div>
  );
}

function Panel(p: {
  face: Face; data: CenteringData; guides: Guides; active: boolean; onActivate: () => void;
  sel: Sel | null; onSelect: (s: Sel) => void; view: View; setView: (f: (v: View) => View) => void;
  mode: Mode; showGuides: boolean; loupe: boolean; loupeMag: number; loupeSize: number; layout: Layout;
  moveGuide: (face: Face, s: Sel, frac: number, save?: boolean) => void; commit: (face: Face) => void; stopLabel?: string;
}) {
  const { face, data, guides, view } = p;
  const auto = data.auto?.[face];
  const eff = data.effective?.[face];
  const vp = (auto?.view_px || [1000, 1400]) as [number, number];
  const [W, H] = vp;
  const box = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 600, h: 800 });
  const [mouse, setMouse] = useState<{ fx: number; fy: number; x: number; y: number } | null>(null);
  const drag = useRef<{ kind: "pan" | "guide"; sel?: Sel; x: number; y: number; v: View } | null>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const fit = Math.min(size.w / W, size.h / H) * 0.96;
  const fw = W * fit, fh = H * fit;
  const tx = size.w / 2 - view.cx * fw * view.z, ty = size.h / 2 - view.cy * fh * view.z;
  const screenPerPx = fit * view.z;
  const src = centeringImage(data.id, face, p.mode, data.auto?.at);
  const setView = p.setView;

  // wheel zoom around the pointer (native listener: React's wheel listener is passive)
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const on = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const mx = e.clientX - r.left - size.w / 2, my = e.clientY - r.top - size.h / 2;
      setView((v) => {
        const z = clamp(v.z * Math.exp(-e.deltaY * 0.0015), 1, MAX_Z);
        const fx = v.cx + mx / (fw * v.z), fy = v.cy + my / (fh * v.z);
        return { z, cx: fx - mx / (fw * z), cy: fy - my / (fh * z) };
      });
    };
    el.addEventListener("wheel", on, { passive: false });
    return () => el.removeEventListener("wheel", on);
  }, [size, fw, fh, setView]);

  const fracAt = (clientX: number, clientY: number) => {
    const r = stage.current!.getBoundingClientRect();
    return { fx: (clientX - r.left) / r.width, fy: (clientY - r.top) / r.height };
  };
  const down = (e: RPointerEvent, s?: Sel) => {
    p.onActivate();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    if (s) {
      e.stopPropagation();
      p.onSelect(s);
      drag.current = { kind: "guide", sel: s, x: e.clientX, y: e.clientY, v: view };
    } else {
      drag.current = { kind: "pan", x: e.clientX, y: e.clientY, v: view };
    }
  };
  const move = (e: RPointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    const { fx, fy } = fracAt(e.clientX, e.clientY);
    setMouse({ fx, fy, x: e.clientX - r.left, y: e.clientY - r.top });
    const d = drag.current;
    if (!d) return;
    if (d.kind === "pan") {
      setView(() => ({ ...d.v, cx: d.v.cx - (e.clientX - d.x) / (fw * d.v.z), cy: d.v.cy - (e.clientY - d.y) / (fh * d.v.z) }));
    } else if (d.sel) {
      p.moveGuide(face, d.sel, isV(d.sel.side) ? fx : fy);
    }
  };
  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (d?.kind === "guide") p.commit(face);
  };

  const o = guides.outer as Required<Frac>;
  const span = (s: SideName): [number, number] => {
    // guides cover the middle of each edge only, so they never cross a corner
    if (isV(s)) return [(o.top + 0.08 * (o.bottom - o.top)) * H, (o.top + 0.92 * (o.bottom - o.top)) * H];
    return [(o.left + 0.08 * (o.right - o.left)) * W, (o.left + 0.92 * (o.right - o.left)) * W];
  };
  // the automatic guides, faint and dotted, under a person's guides (to compare the two)
  const ghosts = () => {
    if (!auto || !(guides.fromManual || guides.touched.length)) return null;
    return (["outer", "inner"] as GuideSet[]).flatMap((set) =>
      SIDE_NAMES.filter((s) => auto[set]?.[s] != null && (set === "outer" || auto.borders?.[s]?.measured)).map((s) => {
        const f = auto[set]![s] as number;
        const [a, b] = span(s);
        const xy = isV(s) ? { x1: f * W, x2: f * W, y1: a, y2: b } : { x1: a, x2: b, y1: f * H, y2: f * H };
        return <line key={`ghost.${set}.${s}`} {...xy} className={`gl ghost ${set}`} vectorEffect="non-scaling-stroke" />;
      }));
  };
  const lines = (keyPrefix: string, withHit: boolean) =>
    (["outer", "inner"] as GuideSet[]).flatMap((set) =>
      SIDE_NAMES.map((s) => {
        const f = guides[set][s] as number;
        const [a, b] = span(s);
        const k = `${set}.${s}`;
        const placeholder = !guides.detected.includes(k) && !guides.touched.includes(k);
        const manual = guides.touched.includes(k) || (guides.fromManual && guides.detected.includes(k));
        const on = p.sel?.set === set && p.sel?.side === s;
        const xy = isV(s) ? { x1: f * W, x2: f * W, y1: a, y2: b } : { x1: a, x2: b, y1: f * H, y2: f * H };
        return (
          <g key={`${keyPrefix}${k}`}>
            <line {...xy} className={`gl ${set} ${manual ? "man" : ""} ${on ? "sel" : ""} ${placeholder ? "ph" : ""}`} vectorEffect="non-scaling-stroke" />
            {withHit && (
              <line {...xy} className="ghit" vectorEffect="non-scaling-stroke" style={{ cursor: isV(s) ? "ew-resize" : "ns-resize" }}
                onPointerDown={(e) => down(e, { set, side: s })} />
            )}
          </g>
        );
      }),
    );

  // live numbers: the person's guides when changed, otherwise the stored (automatic or manual) result
  const changed = guides.touched.length > 0;
  const live = liveAxes(guides.outer, guides.inner, vp, auto?.dpi || 600, p.layout);
  const shownAxes: Record<string, Axis> = changed || !eff?.axes ? live.axes : eff.axes;
  const keepLive = new Set([...guides.detected, ...guides.touched]);
  const grades = Object.entries(data.evaluation.grades).sort((a, b) => Number(b[0]) - Number(a[0]));
  const loupeAt = mouse && p.loupe ? mouse : null;
  const R = p.loupeSize / 2;
  const lw = p.loupeSize / (screenPerPx * p.loupeMag);
  return (
    <section className={`ci-panel ${p.active ? "active" : ""}`} onPointerDown={p.onActivate}>
      <div className="ci-head">
        <b>{face === "front" ? "Front" : "Back"}</b>
        <span className={`tag ${eff?.source === "manual" || changed ? "man" : "auto"}`}>{changed ? "editing" : eff?.source === "manual" ? "manual guides" : "automatic"}</span>
        {data.references?.[face] && (
          <span className="tag ok" title={`${data.references[face]!.reason.replace(/_/g, " ")}${data.references[face]!.note ? `: ${data.references[face]!.note}` : ""}`}>
            verified reference ({data.references[face]!.split})
          </span>
        )}
        {auto?.version && <span className="dim small">{auto.version}{auto.print_layout === "full_art" ? " · full art" : ""}</span>}
        {auto?.angle_deg != null && <span className="dim small">rotation corrected {auto.angle_deg.toFixed(2)}°</span>}
        {eff?.confidence && <span className="dim small">confidence {eff.confidence}</span>}
        <span className="spacer" />
        <span className="dim small">{(screenPerPx).toFixed(2)} screen px per scan px</span>
      </div>
      <div className="ci-view" ref={box} onPointerDown={(e) => down(e)} onPointerMove={move} onPointerUp={up} onPointerLeave={() => setMouse(null)}>
        <div ref={stage} className="ci-stage" style={{ width: fw, height: fh, transform: `translate(${tx}px, ${ty}px) scale(${view.z})` }}>
          <img src={src} alt={`${face} scan`} draggable={false} style={{ imageRendering: screenPerPx > 3 ? "pixelated" : "auto" }} />
          {p.showGuides && (
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="ci-svg">
              {ghosts()}
              {lines("", true)}
            </svg>
          )}
        </div>
        {loupeAt && (
          <div className="ci-loupe" style={{ width: p.loupeSize, height: p.loupeSize, left: loupeAt.x - R, top: loupeAt.y - R }}>
            <svg viewBox={`${loupeAt.fx * W - lw / 2} ${loupeAt.fy * H - lw / 2} ${lw} ${lw}`} width={p.loupeSize} height={p.loupeSize}>
              <image href={src} width={W} height={H} style={{ imageRendering: "pixelated" }} />
              {p.showGuides && lines("l-", false)}
              <line x1={loupeAt.fx * W} x2={loupeAt.fx * W} y1={loupeAt.fy * H - lw * 0.08} y2={loupeAt.fy * H + lw * 0.08} className="cross" vectorEffect="non-scaling-stroke" />
              <line y1={loupeAt.fy * H} y2={loupeAt.fy * H} x1={loupeAt.fx * W - lw * 0.08} x2={loupeAt.fx * W + lw * 0.08} className="cross" vectorEffect="non-scaling-stroke" />
            </svg>
          </div>
        )}
        {p.stopLabel && <div className="ci-stoplabel">{p.stopLabel}</div>}
      </div>
      <div className="ci-read">
        {auto?.status === "abstained" && !changed && eff?.source !== "manual" && (
          <div className="warn-t small">Automatic measurement abstained: {auto.why}. Place the guides by hand (dashed guides are placeholders, not measurements).</div>
        )}
        <table className="ci-tab">
          <thead>
            <tr>
              <th>Axis</th><th>Ratio</th><th>±</th><th>Borders (mm)</th>
              {grades.map(([g, ge]) => <th key={g} title={ge.verified ? "verified from the company's published standard" : "not verified: secondary source"}>{ge.label.split(" (")[0]}{ge.verified ? "" : "*"} ≤{face === "front" ? ge.limits.front : ge.limits.back}</th>)}
            </tr>
          </thead>
          <tbody>
            {PAIRS[p.layout].map(([a, b]) => {
              const k = `${a}_${b}`;
              const ax = shownAxes[k];
              const bord = (s: SideName) => {
                if (changed) return live.widths[s] != null && keepLive.has(`inner.${s}`) && keepLive.has(`outer.${s}`) ? (live.widths[s] as number).toFixed(2) : "n/a";
                const bb = eff?.borders?.[s];
                return bb?.width_mm != null && bb.measured ? bb.width_mm.toFixed(2) : "n/a";
              };
              const valid = !changed || [a, b].every((s) => keepLive.has(`inner.${s}`) && keepLive.has(`outer.${s}`));
              return (
                <tr key={k}>
                  <td>{axisLabel(k)}</td>
                  <td className="mono">{valid && ax?.status === "measured" ? ax.ratio : "n/a"}</td>
                  <td className="mono">{valid && ax?.status === "measured" ? ax.uncertainty_pts?.toFixed(1) : ""}</td>
                  <td className="mono">{a[0].toUpperCase()} {bord(a)} · {b[0].toUpperCase()} {bord(b)}</td>
                  {grades.map(([g, ge]) => {
                    const v = valid ? verdictOf(ax, face === "front" ? ge.limits.front : ge.limits.back) : "insufficient";
                    return <td key={g}><span className={`vd ${v}`}>{VERDICT_LABEL[v]}</span></td>;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
        {Object.entries(shownAxes).filter(([, ax]) => ax.status === "abstained" && ax.why && !changed).map(([k, ax]) => (
          <div key={k} className="dim small">{axisLabel(k)} not measured: {ax.why}</div>
        ))}
        {p.sel && (
          <div className="small mono">
            selected: {p.sel.set} {p.sel.side} at {((guides[p.sel.set][p.sel.side] as number) * (isV(p.sel.side) ? W : H)).toFixed(1)} px
          </div>
        )}
      </div>
    </section>
  );
}

function StopReadout({ data, stop }: { data: CenteringData; stop: (typeof STOPS)[number] }) {
  const c = data.condition;
  const obs = c.observations.filter((o) => o.region === `${stop.kind} ${stop.name}`);
  return (
    <div className="ci-stop">
      <b>{stop.label}</b>
      {(["front", "back"] as Face[]).map((f) => {
        const s = c.sides[f];
        if (!s) return <span key={f} className="dim">{f}: no condition measurements</span>;
        if (s.measurable === false) return <span key={f} className="dim">{f}: not measurable ({s.why})</span>;
        if (stop.kind === "corner") {
          const v = s.corners[stop.name];
          return (
            <span key={f}>
              {f}: {v?.measurable === false ? `not measurable (${v.why})` :
                `wear ${v?.wear?.toFixed(3) ?? "n/a"} (missing ${v?.missing?.toFixed(3) ?? "n/a"}, whitening ${v?.whitening == null ? "not assessable" : v.whitening.toFixed(3)})`}
            </span>
          );
        }
        const v = s.edges[stop.name];
        return (
          <span key={f}>
            {f}: {v?.assessable ? `whitening ${v.whitening?.toFixed(3)}` : "whitening not assessable on this border"}, nicks {v?.nicks == null ? "n/a" : v.nicks.toFixed(3)}
          </span>
        );
      })}
      {obs.map((o, i) => <span key={i} className={o.severity === "minor" ? "warn-t" : "err-t"}>{o.side}: {o.kind} ({o.severity})</span>)}
      <span className="dim small">source: {c.source || "none"} · thresholds provisional</span>
    </div>
  );
}
