import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { imageUrl, money, photoUrl, productImageUrl, review, uploadPhoto } from "./api";
import type { CardDetail, CatalogHit, ConditionAssessment, Option, ReviewItem, ReviewSession } from "./api";
import { CenteringInspector } from "./CenteringInspector";
import { ACTION_LABELS, OPTION_ACTION, isTyping, keyLabel, loadKeys, resolve } from "./keys";
import type { ActionName } from "./keys";
import { Loupe, Viewer } from "./Viewer";
import { REGIONS, inImage, regionStyle, useViewer } from "./regions";
import type { Overlay } from "./Viewer";
import type { Box } from "./regions";

const QUESTION_LABEL: Record<string, string> = {
  candidates: "Choose product",
  search: "Search catalog",
  edition: "Edition",
  finish: "Finish",
  condition: "Condition",
  image: "Image exception",
  done: "Resolved",
};
const IDLE_MS = 30_000;
const STORE = "pcs.review.state.v1";

function useActiveTime(cardId: string | null) {
  // Active interaction time for the current card: counted only while the page is visible and
  // the last input was within IDLE_MS (idle time excluded).
  const acc = useRef(0);
  const last = useRef(0);
  const tick = useRef(0);
  useEffect(() => {
    acc.current = 0;
    last.current = Date.now();
    tick.current = Date.now();
    const bump = () => {
      last.current = Date.now();
    };
    const t = window.setInterval(() => {
      const now = Date.now();
      if (document.visibilityState === "visible" && now - last.current < IDLE_MS) acc.current += now - tick.current;
      tick.current = now;
    }, 250);
    window.addEventListener("keydown", bump);
    window.addEventListener("mousemove", bump);
    window.addEventListener("mousedown", bump);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("keydown", bump);
      window.removeEventListener("mousemove", bump);
      window.removeEventListener("mousedown", bump);
    };
  }, [cardId]);
  return useCallback(() => Math.round(acc.current), []);
}

function preload(ids: string[], qc: ReturnType<typeof useQueryClient>) {
  for (const id of ids) {
    qc.prefetchQuery({ queryKey: ["rcard", id], queryFn: () => review.card(id), staleTime: 30_000 });
    const im = new Image();
    im.src = imageUrl(id, "front");
  }
}

export function ReviewWorkspace({ onOpenCard }: { onOpenCard?: (id: string) => void }) {
  const qc = useQueryClient();
  const saved = useMemo(() => {
    try {
      return JSON.parse(localStorage.getItem(STORE) || "{}");
    } catch {
      return {};
    }
  }, []);
  const [queue, setQueue] = useState<string>(saved.queue || "actionable");
  const [sort, setSort] = useState<string>(saved.sort || "priority");
  const [currentId, setCurrentId] = useState<string | null>(saved.current || null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [highlight, setHighlight] = useState(0);
  const [side, setSide] = useState<"front" | "back">("front");
  const [fullRes, setFullRes] = useState(false);
  const [inspect, setInspect] = useState(() => localStorage.getItem("pcs.review.inspect") === "1");
  const [overlay, setOverlay] = useState(true);
  const [centering, setCentering] = useState(false);
  useEffect(() => localStorage.setItem("pcs.review.inspect", inspect ? "1" : "0"), [inspect]);
  const [toast, setToast] = useState<{ text: string; kind: "ok" | "err" } | null>(null);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [summary, setSummary] = useState<ReviewSession | null>(null);
  const [busy, setBusy] = useState(false);
  const keys = useMemo(loadKeys, []);
  const viewer = useViewer();
  const searchRef = useRef<HTMLInputElement>(null);

  const q = useQuery({ queryKey: ["rqueue", queue, sort], queryFn: () => review.queue(queue, sort) });
  const sessionQ = useQuery({ queryKey: ["rsession"], queryFn: review.currentSession });
  const session = sessionQ.data ?? null;
  const items = useMemo(() => q.data?.items ?? [], [q.data]);
  const ids = useMemo(() => items.map((i) => i.id), [items]);

  // current card: saved/explicit id when still in the queue, else the session position, else the first
  const cur = useMemo(() => {
    if (currentId && ids.includes(currentId)) return currentId;
    if (session?.position_card_id && ids.includes(session.position_card_id)) return session.position_card_id;
    return ids[0] ?? null;
  }, [currentId, ids, session]);
  const idx = cur ? ids.indexOf(cur) : -1;
  const card = useQuery({ queryKey: ["rcard", cur], queryFn: () => review.card(cur as string), enabled: !!cur });
  const d = card.data;
  const activeMs = useActiveTime(cur);
  const suggested = d?.question_detail.kind === "condition" ? d.condition_assessment?.suggested ?? null : null;
  useEffect(() => {
    if (!suggested || !d) return;
    const i = d.question_detail.options.findIndex((o) => o.condition === suggested);
    if (i >= 0) setHighlight(i);
  }, [d?.id, suggested]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    localStorage.setItem(STORE, JSON.stringify({ queue, sort, current: cur }));
  }, [queue, sort, cur]);
  useEffect(() => {
    if (idx >= 0) preload(ids.slice(idx + 1, idx + 6), qc);
  }, [idx, ids, qc]);

  const flash = useCallback((text: string, kind: "ok" | "err" = "ok") => {
    setToast({ text, kind });
    window.setTimeout(() => setToast((t) => (t?.text === text ? null : t)), 2600);
  }, []);

  const go = useCallback(
    (id: string | null) => {
      setCurrentId(id);
      setHighlight(0);
      setSide("front");
      setFullRes(false);
      viewer.reset();
      if (id && session) review.setSession(session.id, { position: id }).catch(() => undefined);
    },
    [session, viewer],
  );
  const next = useCallback(() => go(ids[Math.min(ids.length - 1, idx + 1)] ?? null), [go, ids, idx]);
  const prev = useCallback(() => go(ids[Math.max(0, idx - 1)] ?? null), [go, ids, idx]);

  const refresh = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["rqueue"] }),
      qc.invalidateQueries({ queryKey: ["rsession"] }),
      qc.invalidateQueries({ queryKey: ["dashboard"] }),
    ]);
  }, [qc]);

  const act = useCallback(
    async (action: string, payload: Record<string, unknown> = {}, advance = true) => {
      if (!cur || busy) return;
      setBusy(true);
      const following = ids[idx + 1] ?? null;
      try {
        const r = await review.act(cur, action, payload, session?.id ?? null, activeMs());
        qc.setQueryData(["rcard", cur], r.card);
        flash(`${action === "skip" ? "Skipped" : "Saved"}: ${r.card.name ?? cur}`);
        await refresh();
        if (advance) go(following);
      } catch (e) {
        flash((e as Error).message, "err");
      } finally {
        setBusy(false);
      }
    },
    [cur, busy, ids, idx, session, activeMs, qc, flash, refresh, go],
  );

  const choose = useCallback(
    (o: Option, via = "candidate") => {
      const kind = d?.question_detail.kind;
      if (kind === "candidates") return act("select", { product_id: o.product_id, via });
      if (kind === "edition" && o.product_id) return act("edition", { product_id: o.product_id });
      if (kind === "edition" || kind === "finish") return act("printing", { printing: o.printing });
      if (kind === "condition") return act("condition", { condition: o.condition });
      if (kind === "confirm") return act("accept");
    },
    [act, d],
  );

  const undo = useCallback(async () => {
    try {
      const r = await review.undo(session?.id ?? null);
      flash(`Undid ${r.action}`);
      qc.invalidateQueries({ queryKey: ["rcard", r.card_id] });
      await refresh();
      go(r.card_id);
    } catch (e) {
      flash((e as Error).message, "err");
    }
  }, [session, flash, qc, refresh, go]);

  const options = useMemo(() => d?.question_detail.options ?? [], [d]);

  // keyboard
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (centering) return;            // the centering inspector has the keyboard
      if (bulkOpen || summary) {
        if (e.key === "Escape") {
          setBulkOpen(false);
          setSummary(null);
        }
        return;
      }
      if (isTyping(e)) {
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        return;
      }
      const a: ActionName | null = resolve(e, keys);
      if (!a) return;
      e.preventDefault();
      const byAction = (name: ActionName) => options.find((o) => OPTION_ACTION[o.key] === name);
      switch (a) {
        case "accept": {
          const o = options[highlight];
          if (o) choose(o);
          else if (d?.status === "matched" && d.question === "done") act("accept");
          break;
        }
        case "toggleSide":
          setSide((s) => (s === "front" ? "back" : "front"));
          break;
        case "zoom":
          viewer.toggleZoom();
          break;
        case "fullRes":
          setFullRes((f) => !f);
          break;
        case "inspect":
          setInspect((x) => !x);
          break;
        case "overlay":
          setOverlay((x) => !x);
          break;
        case "centering":
          if (cur) setCentering(true);
          break;
        case "skip":
          act("skip");
          break;
        case "bulk":
          act("bulk", {}, false);
          break;
        case "verify":
          act("verify", { note: "needs supplemental photo / physical check" });
          break;
        case "next":
          next();
          break;
        case "prev":
          prev();
          break;
        case "undo":
          undo();
          break;
        case "highlightUp":
          setHighlight((h) => Math.max(0, h - 1));
          break;
        case "highlightDown":
          setHighlight((h) => Math.min(Math.max(0, options.length - 1), h + 1));
          break;
        case "search":
          searchRef.current?.focus();
          break;
        default: {
          const o = byAction(a);
          if (o) choose(o);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [keys, options, highlight, choose, act, next, prev, undo, viewer, d, bulkOpen, summary, centering, cur]);

  const startSession = async () => {
    const s = await review.startSession(queue, sort);
    qc.setQueryData(["rsession"], s);
    flash("Review session started");
  };
  const setStatus = async (status: string) => {
    if (!session) return;
    const s = await review.setSession(session.id, { status });
    if (status === "ended") {
      setSummary(s);
      qc.setQueryData(["rsession"], null);
    } else qc.setQueryData(["rsession"], s);
  };

  const toggleSel = (id: string) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const counts = q.data?.counts ?? {};
  // Condition questions show the lossless whole-card derivative; otherwise the listing view.
  const variant = d?.question_detail.kind === "condition" ? "condition" : "listing";
  const src = cur ? imageUrl(cur, side, fullRes, variant) : "";
  const front = cur ? imageUrl(cur, "front", false, variant) : "";

  return (
    <div className="review">
      {centering && cur && <CenteringInspector cardId={cur} title={d?.name ?? undefined} onClose={() => setCentering(false)} />}
      <aside className="rq">
        <div className="rq-head">
          <select value={queue} onChange={(e) => setQueue(e.target.value)} aria-label="Review queue">
            {Object.entries(q.data?.queues ?? { unresolved: "All unresolved" }).map(([k, label]) => (
              <option key={k} value={k}>
                {label} ({counts[k] ?? 0})
              </option>
            ))}
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
            <option value="scan_order">Scan order</option>
            <option value="value">Highest value</option>
            <option value="spread">Largest price difference</option>
            <option value="priority">Financial impact and uncertainty</option>
            <option value="confidence">Lowest confidence</option>
            <option value="fastest">Fastest to resolve</option>
            <option value="set">Set</option>
            <option value="issue">Issue</option>
          </select>
        </div>
        <div className="rq-meta">
          <span>
            {q.data?.total ?? 0} cards{idx >= 0 ? ` · ${idx + 1} of ${ids.length}` : ""}
          </span>
          {selected.size > 0 && (
            <span className="rq-sel">
              {selected.size} selected
              <button className="link" onClick={() => setBulkOpen(true)}>
                Apply…
              </button>
              <button className="link" onClick={() => setSelected(new Set())}>
                Clear
              </button>
            </span>
          )}
        </div>
        <div className="rq-list" role="listbox" aria-label="Cards to review">
          {q.isLoading && <div className="empty">Loading…</div>}
          {!q.isLoading && items.length === 0 && (
            <div className="empty">
              <b>Nothing to review here.</b>
              <br />
              This queue is empty.
            </div>
          )}
          {items.map((it) => (
            <QueueRow key={it.id} it={it} active={it.id === cur} checked={selected.has(it.id)} onClick={() => go(it.id)} onCheck={() => toggleSel(it.id)} />
          ))}
        </div>
        <div className="sess">
          <button
            className="btn sm ghost"
            title="Queue the unresolved cards in this queue for a thorough second pass on their existing records"
            onClick={async () => {
              try {
                const r = await review.secondPass([], queue);
                flash(`Second pass queued for ${r.queued} card(s)`);
              } catch (e) {
                flash((e as Error).message, "err");
              }
            }}
          >
            Thorough second pass
          </button>
          <span className="dim small">no rescan, same inventory records</span>
        </div>
        <SessionBar session={session} onStart={startSession} onStatus={setStatus} />
      </aside>

      <section className="rv">
        {!cur && <div className="empty big">Select a card</div>}
        {cur && (
          <>
            <div className="rv-top">
              <div className="seg">
                <button className={side === "front" ? "on" : ""} onClick={() => setSide("front")}>
                  Front
                </button>
                <button className={side === "back" ? "on" : ""} onClick={() => setSide("back")} disabled={d ? !d.has_back : false}>
                  Back
                </button>
              </div>
              <button className={`chip ${viewer.view.scale > 1 ? "on" : ""}`} onClick={viewer.toggleZoom}>
                Zoom <kbd>{keyLabel(keys.zoom)}</kbd>
              </button>
              <button className={`chip ${fullRes ? "on" : ""}`} onClick={() => setFullRes((f) => !f)}>
                Full resolution <kbd>{keyLabel(keys.fullRes)}</kbd>
              </button>
              <button className={`chip ${inspect ? "on" : ""}`} onClick={() => setInspect((x) => !x)} disabled={!d?.has_back}>
                Front + back <kbd>{keyLabel(keys.inspect)}</kbd>
              </button>
              <button className={`chip ${overlay ? "on" : ""}`} onClick={() => setOverlay((x) => !x)}>
                Overlays <kbd>{keyLabel(keys.overlay)}</kbd>
              </button>
              <button className="chip" onClick={() => setCentering(true)}>
                Centering <kbd>{keyLabel(keys.centering)}</kbd>
              </button>
              <span className="spacer" />
              <button className="chip" onClick={prev} disabled={idx <= 0}>
                <kbd>{keyLabel(keys.prev)}</kbd> Prev
              </button>
              <button className="chip" onClick={next} disabled={idx >= ids.length - 1}>
                Next <kbd>{keyLabel(keys.next)}</kbd>
              </button>
            </div>
            {(inspect || d?.question_detail.kind === "condition") && d?.has_back && !fullRes ? (
              <div className="dual">
                {(["front", "back"] as const).map((sd) => (
                  <Viewer key={sd} src={cur ? imageUrl(cur, sd, false, variant) : ""} alt={`${sd} of ${cur}`}
                    view={viewer.view} setView={viewer.setView}
                    badge={`${sd.toUpperCase()}${variant === "condition" ? " · condition view" : ""}`}
                    overlays={overlay ? overlaysFor(d, sd) : undefined} />
                ))}
              </div>
            ) : (
              <Viewer
                src={src}
                alt={`${side} of ${cur}`}
                view={viewer.view}
                setView={viewer.setView}
                badge={`${side.toUpperCase()}${fullRes ? " · original scan" : variant === "condition" ? " · condition view" : ""}`}
                overlays={overlay && !fullRes ? overlaysFor(d, side) : undefined}
              />
            )}
            <div className="loupes l12">
              {loupesFor(d).map((l) => {
                const cb: Box = d?.card_box?.[l.side] ?? [0, 0, 1, 1];
                const lsrc = cur ? imageUrl(cur, l.side, false, variant) : "";
                return (
                  <Loupe key={l.id} src={lsrc} box={l.box} cardBox={cb} label={l.label}
                    onClick={() => { if (!inspect || !d?.has_back) setSide(l.side); viewer.focus(inImage(l.box, cb)); }} />
                );
              })}
            </div>
          </>
        )}
      </section>

      <section className="rp">
        {cur && card.isLoading && <div className="empty">Loading card…</div>}
        {card.isError && <div className="error-box">Could not load this card: {(card.error as Error).message}</div>}
        {d && (
          <CardPanel
            d={d}
            keys={keys}
            highlight={highlight}
            setHighlight={setHighlight}
            choose={choose}
            act={act}
            searchRef={searchRef}
            frontSrc={front}
            onOpenCard={onOpenCard}
          />
        )}
      </section>

      {toast && <div className={`toast ${toast.kind}`}>{toast.text}</div>}
      {bulkOpen && (
        <BulkDialog
          ids={[...selected]}
          items={items.filter((i) => selected.has(i.id))}
          onClose={() => setBulkOpen(false)}
          onDone={async (msg) => {
            setBulkOpen(false);
            setSelected(new Set());
            flash(msg);
            await refresh();
          }}
          sessionId={session?.id ?? null}
        />
      )}
      {summary && <SummaryDialog s={summary} onClose={() => setSummary(null)} />}
    </div>
  );
}

function QueueRow({ it, active, checked, onClick, onCheck }: {
  it: ReviewItem;
  active: boolean;
  checked: boolean;
  onClick: () => void;
  onCheck: () => void;
}) {
  return (
    <div className={`rq-row ${active ? "active" : ""}`} onClick={onClick} role="option" aria-selected={active}>
      <input type="checkbox" checked={checked} onChange={onCheck} onClick={(e) => e.stopPropagation()} aria-label={`select ${it.sku}`} />
      <div className="rq-main">
        <div className="rq-name">
          {it.name ?? <i>Unidentified</i>}
          {it.number && <span className="dim"> #{it.number}</span>}
        </div>
        <div className="rq-sub">
          <span className={`q q-${it.question}`}>{QUESTION_LABEL[it.question]}</span>
          <span className="mono dim">{it.sku}</span>
        </div>
      </div>
      <div className="rq-val">
        <div className={it.value.known ? "" : "dim"}>{it.value.known ? money(it.value.max) : "?"}</div>
        {it.flags.includes("high_value") && <span className="tag hv">HV</span>}
        {it.flags.includes("japanese") && <span className="tag">JP</span>}
        {it.flags.includes("stamp") && <span className="tag">ST</span>}
        {it.flags.includes("duplicate") && <span className="tag warn">DUP</span>}
      </div>
    </div>
  );
}

function SessionBar({ session, onStart, onStatus }: {
  session: ReviewSession | null;
  onStart: () => void;
  onStatus: (s: string) => void;
}) {
  if (!session)
    return (
      <div className="sess">
        <span className="dim">No review session: time is not being measured</span>
        <button className="btn sm" onClick={onStart}>
          Start session
        </button>
      </div>
    );
  const s = session.summary;
  return (
    <div className="sess">
      <span className={`dot ${session.status === "active" ? "ok" : "warn"}`} />
      <span>
        {s.cards_reviewed} reviewed · {s.median_seconds_per_card ?? "-"} s median · {s.cards_per_minute ?? "-"}/min
      </span>
      <span className="spacer" />
      {session.status === "active" ? (
        <button className="btn sm ghost" onClick={() => onStatus("paused")}>
          Pause
        </button>
      ) : (
        <button className="btn sm ghost" onClick={() => onStatus("active")}>
          Resume
        </button>
      )}
      <button className="btn sm ghost" onClick={() => onStatus("ended")}>
        End
      </button>
    </div>
  );
}

function CardPanel({ d, keys, highlight, setHighlight, choose, act, searchRef, frontSrc, onOpenCard }: {
  d: CardDetail;
  keys: Record<ActionName, string>;
  highlight: number;
  setHighlight: (n: number) => void;
  choose: (o: Option, via?: string) => void;
  act: (a: string, p?: Record<string, unknown>, adv?: boolean) => void;
  searchRef: React.RefObject<HTMLInputElement | null>;
  frontSrc: string;
  onOpenCard?: (id: string) => void;
}) {
  const qd = d.question_detail;
  const loc = d.location;
  const keyFor = (o: Option) => keyLabel(keys[OPTION_ACTION[o.key]] ?? o.key);
  return (
    <div className="panel">
      <div className="pc-head">
        <div>
          <div className="pc-title">{d.name ?? "Unidentified card"}</div>
          <div className="pc-sub">
            {d.set ?? (d.base_identity?.number ? `number ${d.base_identity.number}` : "no set")}
            {d.number && d.set ? ` · #${d.number}` : ""}
            {d.printing ? ` · ${d.printing}` : ""}
          </div>
        </div>
        <button className="link" onClick={() => onOpenCard?.(d.id)}>
          Details
        </button>
      </div>
      <div className="facts">
        <Fact k="Location" v={loc.box ? `Box ${loc.box} · Row ${loc.row} · Pos ${loc.position}${loc.provisional ? " (recount)" : ""}` : "unassigned"} />
        <Fact k="SKU" v={<span className="mono">{d.sku}</span>} />
        <Fact k="Value" v={d.value.known ? (d.value.min === d.value.max ? money(d.value.min) : `${money(d.value.min)} to ${money(d.value.max)}`) : "unknown"} hint={d.value.reason} />
        <Fact k="Est. net" v={money(d.expected_net)} hint="from the minimum plausible value, after assumed fees and shipping" />
        <Fact k="Priority" v={d.priority_reason} />
      </div>
      <div className="why">
        <div className="why-label">Why this card needs review</div>
        <div>{qd.prompt}</div>
        {d.evidence.slice(-2).map((e, i) => (
          <div key={i} className="dim small">
            {e}
          </div>
        ))}
      </div>

      <div className="question">
        <div className="q-title">
          <span className={`q q-${qd.kind}`}>{QUESTION_LABEL[qd.kind]}</span>
          {qd.note && <span className="dim small">{qd.note}</span>}
        </div>

        {qd.kind === "candidates" && (
          <div className="cands">
            {qd.options.map((o, i) => (
              <button key={o.product_id} className={`cand ${i === highlight ? "hl" : ""}`} onClick={() => choose(o)} onMouseEnter={() => setHighlight(i)}>
                <img src={productImageUrl(o.product_id as number)} alt={o.label} loading="lazy" />
                <div className="cand-body">
                  <div className="cand-name">
                    <kbd>{keyFor(o)}</kbd> {o.label}
                  </div>
                  <div className="dim small">
                    {o.set} · #{o.number} {o.language === "Japanese" ? "· JP" : ""}
                  </div>
                  <div className="small">
                    {o.price_min != null ? (o.price_min === o.price_max ? money(o.price_min) : `${money(o.price_min)} to ${money(o.price_max)}`) : "no price"}
                    {o.visual_distance != null && <span className="dim"> · visual {o.visual_distance.toFixed(2)}</span>}
                  </div>
                  {o.support && <div className="dim small">found by {o.support}</div>}
                  {(o.differences ?? []).length > 0 && <div className="diff">{(o.differences ?? []).join(" · ")}</div>}
                </div>
              </button>
            ))}
            {qd.options[highlight]?.product_id && (
              <Compare scan={frontSrc} scanBox={d.card_box?.front} refSrc={productImageUrl(qd.options[highlight].product_id as number)} label={qd.options[highlight].set ?? ""} />
            )}
          </div>
        )}

        {qd.kind === "condition" && <ConditionSuggestion a={d.condition_assessment ?? null} />}
        {qd.kind === "confirm" && (
          <div className="opts">
            {qd.options.map((o) => (
              <button key={o.key} className="opt hl" onClick={() => act("accept")}>
                <kbd>{keyLabel(keys.accept)}</kbd>
                <span className="opt-label">{o.label}</span>
              </button>
            ))}
          </div>
        )}
        {(qd.kind === "finish" || qd.kind === "edition" || qd.kind === "condition") && (
          <div className="opts">
            {qd.options.map((o, i) => (
              <button key={o.key + o.label} className={`opt ${i === highlight ? "hl" : ""}`} onClick={() => choose(o)} onMouseEnter={() => setHighlight(i)}>
                <kbd>{keyFor(o)}</kbd>
                <span className="opt-label">{o.label}</span>
                <span className="dim small">{o.price_min != null ? money(o.price_min) : qd.kind === "condition" ? "" : "no price"}</span>
              </button>
            ))}
          </div>
        )}

        {(qd.kind === "finish" || qd.kind === "edition") && <Photos d={d} />}

        {qd.kind === "search" && <SearchBox searchRef={searchRef} onPick={(h) => choose({ key: "", label: h.name, product_id: h.product_id }, "search")} extracted={d.extracted_text} base={d.base_identity} />}

        {qd.kind === "image" && <div className="error-box">{qd.prompt}</div>}
        {qd.kind === "done" && <div className="ok-box">Identification, printing and condition are resolved.</div>}
      </div>

      <div className="actions">
        <button className="btn ghost sm" onClick={() => act("skip")}>
          Skip <kbd>{keyLabel(keys.skip)}</kbd>
        </button>
        <button className="btn ghost sm" onClick={() => act("bulk", {}, false)}>
          Bulk <kbd>{keyLabel(keys.bulk)}</kbd>
        </button>
        <button className="btn ghost sm" onClick={() => act("verify", { note: "needs supplemental photo / physical check" })}>
          Verify / photo <kbd>{keyLabel(keys.verify)}</kbd>
        </button>
        <span className="dim small">
          Undo <kbd>{keyLabel(keys.undo)}</kbd>
        </span>
      </div>
      {d.flags.length > 0 && (
        <div className="flags">
          {d.flags.map((f) => (
            <span key={f} className="tag">
              {f.replace(/_/g, " ")}
            </span>
          ))}
        </div>
      )}
      {d.printing_status && !("error" in d.printing_status) && <PrintingPanel ps={d.printing_status} />}
      <details className="more">
        <summary>Evidence and history</summary>
        <ul className="ev">
          {d.evidence.map((e, i) => (
            <li key={i}>{e}</li>
          ))}
        </ul>
        <div className="dim small">
          {d.id_version} · readers {(d.readers ?? []).join(", ")} · {d.id_seconds ?? "?"} s
        </div>
        {d.history.length > 0 && (
          <ul className="ev">
            {d.history.map((h) => (
              <li key={h.id} className={h.undone ? "strike" : ""}>
                {new Date(h.created_at * 1000).toLocaleTimeString()} {h.action} {h.payload !== "{}" ? h.payload : ""} ({(h.active_ms / 1000).toFixed(1)} s)
              </li>
            ))}
          </ul>
        )}
      </details>
      <KeyHints keys={keys} />
    </div>
  );
}

function Photos({ d }: { d: CardDetail }) {
  const qc = useQueryClient();
  const [err, setErr] = useState<string | null>(null);
  const onFile = async (f: File | undefined) => {
    if (!f) return;
    try {
      await uploadPhoto(d.id, "angled_light", f);
      setErr(null);
      qc.invalidateQueries({ queryKey: ["rcard", d.id] });
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="photos">
      <div className="dim small">
        Supplemental photo: a phone photo under light at an angle shows foil that a flatbed scan may not.
      </div>
      <div className="row">
        {d.photos.map((p) => (
          <a key={p.n} href={photoUrl(d.id, p.n)} target="_blank" rel="noreferrer">
            <img className="photo-thumb" src={photoUrl(d.id, p.n)} alt={p.kind} />
          </a>
        ))}
        <label className="btn ghost sm">
          Attach photo
          <input type="file" accept="image/*" capture="environment" hidden onChange={(e) => onFile(e.target.files?.[0])} />
        </label>
      </div>
      {err && <div className="error-box">{err}</div>}
    </div>
  );
}

function Fact({ k, v, hint }: { k: string; v: React.ReactNode; hint?: string }) {
  return (
    <div className="fact" title={hint}>
      <span className="fk">{k}</span>
      <span className="fv">{v}</span>
    </div>
  );
}

function Compare({ scan, refSrc, label, scanBox }: { scan: string; refSrc: string; label: string; scanBox?: Box }) {
  const regions = REGIONS.filter((r) => ["stamp", "num_l", "num_r", "symbol"].includes(r.id));
  return (
    <div className="compare">
      <div className="cmp-head">
        <span>Scan</span>
        <span>Catalog: {label}</span>
      </div>
      {regions.map((r) => (
        <div key={r.id} className="cmp-row">
          <div className="cmp-img" style={regionStyle(scan, r.box, scanBox)} title={r.label} />
          <div className="cmp-img" style={regionStyle(refSrc, r.box)} title={r.label} />
        </div>
      ))}
    </div>
  );
}

function SearchBox({ searchRef, onPick, extracted, base }: {
  searchRef: React.RefObject<HTMLInputElement | null>;
  onPick: (h: CatalogHit) => void;
  extracted: string[];
  base: { name: string | null; number: string | null } | null;
}) {
  const [text, setText] = useState(() => [base?.name, base?.number].filter(Boolean).join(" "));
  const [term, setTerm] = useState(text);
  const [hl, setHl] = useState(0);
  useEffect(() => {
    const t = window.setTimeout(() => setTerm(text), 220);
    return () => window.clearTimeout(t);
  }, [text]);
  const res = useQuery({ queryKey: ["csearch", term], queryFn: () => review.search(term), enabled: term.trim().length >= 2 });
  const hits = res.data ?? [];
  return (
    <div className="search">
      <input
        ref={searchRef}
        value={text}
        placeholder="Name, set or number (e.g. pikachu 58/102)"
        onChange={(e) => {
          setText(e.target.value);
          setHl(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setHl((h) => Math.min(hits.length - 1, h + 1));
          if (e.key === "ArrowUp") setHl((h) => Math.max(0, h - 1));
          if (e.key === "Enter" && hits[hl]) onPick(hits[hl]);
        }}
      />
      {extracted.length > 0 && <div className="dim small">Read from the card: {extracted.join(" · ")}</div>}
      <div className="hits">
        {res.isFetching && <div className="dim small">Searching…</div>}
        {hits.map((h, i) => (
          <button key={h.product_id} className={`hit ${i === hl ? "hl" : ""}`} onClick={() => onPick(h)} onMouseEnter={() => setHl(i)}>
            <img src={productImageUrl(h.product_id)} alt="" loading="lazy" />
            <span>
              <b>{h.name}</b>
              <span className="dim small">
                {" "}
                {h.set} · #{h.number} {h.language === "Japanese" ? "· JP" : ""}
              </span>
            </span>
            <span className="small">{money(h.price_max)}</span>
          </button>
        ))}
        {term.trim().length >= 2 && !res.isFetching && hits.length === 0 && <div className="dim small">No catalog match.</div>}
      </div>
    </div>
  );
}

function KeyHints({ keys }: { keys: Record<ActionName, string> }) {
  const shown: ActionName[] = ["accept", "toggleSide", "zoom", "skip", "bulk", "verify", "prev", "next", "undo", "search"];
  return (
    <div className="hints">
      {shown.map((a) => (
        <span key={a}>
          <kbd>{keyLabel(keys[a])}</kbd> {ACTION_LABELS[a].replace(/ \(.*\)/, "")}
        </span>
      ))}
    </div>
  );
}

function BulkDialog({ ids, items, onClose, onDone, sessionId }: {
  ids: string[];
  items: ReviewItem[];
  onClose: () => void;
  onDone: (msg: string) => void;
  sessionId: string | null;
}) {
  const [action, setAction] = useState("condition");
  const [value, setValue] = useState("NM");
  const [ack, setAck] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => {
    const payload = action === "condition" ? { condition: value } : action === "printing" ? { printing: value } : {};
    try {
      const r = await review.bulk(ids, action, payload, sessionId);
      onDone(`Applied to ${r.applied.length} cards${r.failed.length ? `, ${r.failed.length} refused` : ""}`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="modal-bg" role="dialog" aria-modal="true">
      <div className="modal">
        <h3>Apply to {ids.length} physically distinct cards</h3>
        <p className="dim">
          Each card is recorded separately and can be undone one by one. Nothing is applied to cards you did not select.
        </p>
        <div className="row">
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="condition">Condition</option>
            <option value="printing">Finish (printing)</option>
            <option value="bulk">Toggle bulk</option>
            <option value="verify">Flag for verification</option>
          </select>
          {action === "condition" && (
            <select value={value} onChange={(e) => setValue(e.target.value)}>
              {["NM", "LP", "MP", "HP", "DMG"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          )}
          {action === "printing" && (
            <select value={value} onChange={(e) => setValue(e.target.value)}>
              {["Normal", "Holofoil", "Reverse Holofoil", "1st Edition", "Unlimited"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          )}
        </div>
        <div className="bulk-list">
          {items.map((i) => (
            <div key={i.id} className="small">
              <span className="mono">{i.sku}</span> {i.name ?? "Unidentified"}
            </div>
          ))}
        </div>
        <label className="ack">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I checked these {ids.length} cards individually
        </label>
        {err && <div className="error-box">{err}</div>}
        <div className="row end">
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn" disabled={!ack} onClick={run}>
            Apply to {ids.length}
          </button>
        </div>
      </div>
    </div>
  );
}

function SummaryDialog({ s, onClose }: { s: ReviewSession; onClose: () => void }) {
  const m = s.summary;
  return (
    <div className="modal-bg" role="dialog" aria-modal="true">
      <div className="modal">
        <h3>Review session summary</h3>
        <div className="kv">
          <span>Cards reviewed</span>
          <b>{m.cards_reviewed}</b>
          <span>Active time</span>
          <b>{m.active_minutes} min</b>
          <span>Median / P95 per card</span>
          <b>
            {m.median_seconds_per_card ?? "-"} s / {m.p95_seconds_per_card ?? "-"} s
          </b>
          <span>Cards per minute</span>
          <b>{m.cards_per_minute ?? "-"}</b>
          <span>Actions per card</span>
          <b>{m.actions_per_card ?? "-"}</b>
          <span>Corrections per 100 cards</span>
          <b>{m.corrections_per_100 ?? "-"}</b>
          <span>Completion of the queue</span>
          <b>{m.completion_rate != null ? `${Math.round(m.completion_rate * 100)}%` : "-"}</b>
          <span>Undone actions</span>
          <b>{m.undone}</b>
        </div>
        <p className="dim small">Measured: active interaction time only, idle gaps over 30 s excluded.</p>
        <div className="row end">
          <button className="btn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ inspection helpers

type Side = "front" | "back";
// corner regions as fractions of the card (about 7 x 7 mm on a 63 x 88 mm card)
const CORNERS: { id: string; label: string; box: Box }[] = [
  { id: "tl", label: "TL", box: [0, 0, 0.11, 0.08] },
  { id: "tr", label: "TR", box: [0.89, 0, 1, 0.08] },
  { id: "bl", label: "BL", box: [0, 0.92, 0.11, 1] },
  { id: "br", label: "BR", box: [0.89, 0.92, 1, 1] },
];

function pad(b: Box, px = 0.03, py = 0.02): Box {
  return [Math.max(0, b[0] - px), Math.max(0, b[1] - py), Math.min(1, b[2] + px), Math.min(1, b[3] + py)];
}

/** Magnifiers: the eight corners (front and back), then the regions found on this card (collector
 * number and set code from OCR, anniversary logo from the detector). Fixed positions are used
 * only for the number when OCR did not locate it. */
function loupesFor(d: CardDetail | undefined): { id: string; side: Side; label: string; box: Box }[] {
  const out: { id: string; side: Side; label: string; box: Box }[] = [];
  for (const sd of (d?.has_back ? ["front", "back"] : ["front"]) as Side[])
    for (const c of CORNERS) out.push({ id: `${sd}-${c.id}`, side: sd, label: `${sd === "front" ? "Front" : "Back"} ${c.label}`, box: c.box });
  const r = d?.regions ?? {};
  if (r.number) out.push({ id: "num", side: "front", label: "Number", box: pad(r.number) });
  else out.push({ id: "num", side: "front", label: "Number (usual place)", box: REGIONS.find((x) => x.id === "num_r")!.box });
  if (r.set_code && JSON.stringify(r.set_code) !== JSON.stringify(r.number)) out.push({ id: "code", side: "front", label: "Set code", box: pad(r.set_code) });
  if (r.stamp) out.push({ id: "stamp", side: "front", label: "Anniversary logo", box: pad(r.stamp, 0.02, 0.015) });
  return out;
}

/** Condition overlays for one side: measured regions (boxes are fractions of the condition/listing image). */
function overlaysFor(d: CardDetail | undefined, sd: Side): Overlay[] {
  const a = d?.condition_assessment;
  if (!a) return [];
  return a.regions
    .filter((r) => r.side === sd && (r.severity !== "none" || r.kind === "corner"))
    .map((r) => ({ box: r.box, label: `${r.kind} ${r.name}${r.severity !== "none" ? `: ${r.severity}` : ""}`, severity: r.severity }));
}

// Model outcome as recorded: an answer, an abstention ("unsure") or a technical failure, which is
// never shown as the model's opinion.
function modelLine(a: ConditionAssessment): string {
  const att = a.model_attempts ?? [];
  if (!att.length) return a.model?.name ? `model ${a.model.name}` : "measurements only";
  return att.map((x) => `${x.model}: ${x.outcome === "technical_failure" ? `no answer (${x.reason ?? "failed"})` :
    x.outcome === "abstained" ? "unsure" : "answered"}`).join(" · ");
}

function ConditionSuggestion({ a }: { a: ConditionAssessment | null }) {
  if (!a) return <div className="cond-box dim small">Condition suggestion pending (computed in the background for cards worth listing).</div>;
  const issues = a.observations.filter((o) => o.severity !== "none");
  return (
    <div className="cond-box">
      <div className="row">
        <span className="dim small">Suggested condition</span>
        <span className="cond-grade">{a.suggested ?? "no suggestion"}</span>
        <span className={`state ${a.confidence === "medium" ? "st-info" : "st-warn"}`}>confidence {a.confidence}</span>
        <span className="spacer" />
        <span className="dim small" title={a.version}>{modelLine(a)}</span>
      </div>
      {issues.length > 0 && (
        <ul className="cond-obs small">
          {issues.slice(0, 6).map((o, i) => <li key={i}><b>{o.side}</b> {o.region}: {o.kind} ({o.severity})</li>)}
        </ul>
      )}
      <ul className="cond-obs small dim">
        {a.reasons.slice(-3).map((r, i) => <li key={i}>{r}</li>)}
      </ul>
      <div className="dim small">Provisional suggestion from the scans (uncalibrated), not a grade or a validated condition: confirm or correct with 1 to 5 (Enter accepts the highlighted one).</div>
    </div>
  );
}

// milestone 11: which catalog card vs which physical printing, with every plausible printing and
// its reference value (catalog prices, never proceeds; foil and texture are not detected)
function PrintingPanel({ ps }: { ps: import("./api").PrintingStatus }) {
  const money = (v: number | null | undefined) => (v == null ? "no price" : `$${v.toFixed(2)}`);
  return (
    <div className={`printing-panel ${ps.exact_printing_identified ? "ok" : "open"}`} aria-label="printing status">
      <div className="small">
        <b>Product</b> {ps.product_identified ? "identified" : "not identified"} · <b>Exact printing</b>{" "}
        {ps.exact_printing_identified ? `identified (${ps.printing})` : "not established"}
        {ps.premium_labels.length > 0 && <span className="dim"> · {ps.premium_labels.join(", ")}</span>}
      </div>
      {!ps.exact_printing_identified && ps.options.length > 0 && (
        <table className="grid compact small">
          <tbody>
            {ps.options.slice(0, 8).map((o, i) => (
              <tr key={i}>
                <td>{o.kind === "printing" ? o.printing : o.name}</td>
                <td className="dim">{o.kind === "printing" ? "this product" : o.set}</td>
                <td className="num">{o.kind === "printing" ? money(o.price) : o.price_min != null && o.price_max !== o.price_min ? `${money(o.price_min)} to ${money(o.price_max)}` : money(o.price_max)}</td>
              </tr>))}
          </tbody>
        </table>)}
      {!ps.exact_printing_identified && ps.open.length > 0 && <div className="dim small">Open: {ps.open.join("; ")}</div>}
    </div>
  );
}
