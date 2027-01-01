import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { imageUrl, inventory, money, review } from "./api";
import { CardOps } from "./CardOps";
import type { Draft } from "./ops";
import type { LayoutCard } from "./api";

export function InventoryView({ onOpenCard }: { onOpenCard: (id: string) => void }) {
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [removed, setRemoved] = useState(false);
  const batches = useQuery({ queryKey: ["batches"], queryFn: inventory.batches });
  const [batch, setBatch] = useState<string | null>(null);
  const activeBatch = batch ?? batches.data?.[0]?.id ?? null;
  useEffect(() => {
    const t = window.setTimeout(() => setTerm(text), 200);
    return () => window.clearTimeout(t);
  }, [text]);
  const res = useQuery({ queryKey: ["inv", term, removed], queryFn: () => inventory.search(term, removed) });
  const layout = useQuery({ queryKey: ["layout", activeBatch], queryFn: () => inventory.layout(activeBatch as string), enabled: !!activeBatch });

  return (
    <div className="inv">
      <section className="box">
        <div className="row">
          <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Find a card: SKU (PKM-B001-R02-0047), name, set or number" autoFocus />
          <label className="small">
            <input type="checkbox" checked={removed} onChange={(e) => setRemoved(e.target.checked)} /> include sold/removed
          </label>
          <a className="btn ghost sm" href={`/api/inventory/labels${activeBatch ? `?session_id=${activeBatch}` : ""}`} target="_blank" rel="noreferrer">
            Print labels
          </a>
        </div>
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>SKU</th>
                <th>Box</th>
                <th>Row</th>
                <th>Pos</th>
                <th>Div</th>
                <th>Card</th>
                <th>Set</th>
                <th>#</th>
                <th>Printing</th>
                <th>Cond.</th>
                <th className="num">Price</th>
                <th>State</th>
              </tr>
            </thead>
            <tbody>
              {(res.data ?? []).slice(0, 300).map((r) => (
                <tr key={r.id} onClick={() => onOpenCard(r.id)} className={r.removed ? "removed" : ""}>
                  <td className="mono">{r.sku}</td>
                  <td>{r.box}</td>
                  <td>{r.row}</td>
                  <td>
                    {r.position}
                    {r.provisional ? "?" : ""}
                  </td>
                  <td>{r.divider}</td>
                  <td>{r.name ?? <i className="dim">unidentified</i>}</td>
                  <td className="dim">{r.set}</td>
                  <td className="dim">{r.number}</td>
                  <td>{r.printing ?? <span className="dim">?</span>}</td>
                  <td>{r.condition ?? <span className="dim">-</span>}</td>
                  <td className="num">{r.price_cents ? money(r.price_cents / 100) : "-"}</td>
                  <td>{r.removed ? <span className="tag">{r.removed.reason}</span> : <span className="dim small">{r.status}</span>}</td>
                </tr>
              ))}
              {res.data && res.data.length === 0 && (
                <tr>
                  <td colSpan={12} className="empty">
                    No cards match.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      <section className="box">
        <div className="row">
          <h4 className="grow">Batch storage map (physical feed order)</h4>
          <select value={activeBatch ?? ""} onChange={(e) => setBatch(e.target.value)} aria-label="Batch">
            {(batches.data ?? []).map((b) => (
              <option key={b.id} value={b.id}>
                {b.id} ({b.cards})
              </option>
            ))}
          </select>
        </div>
        {layout.data && <BatchMap cards={layout.data.cards} onOpen={onOpenCard} />}
        <div className="legend small">
          <span className="sw ok" /> resolved <span className="sw warn" /> needs review <span className="sw q" /> quarantined / skipped <span className="sw gone" /> removed
        </div>
      </section>
    </div>
  );
}

function BatchMap({ cards, onOpen }: { cards: LayoutCard[]; onOpen: (id: string) => void }) {
  const rows = useMemo(() => {
    const m = new Map<string, LayoutCard[]>();
    for (const c of cards) {
      const k = `Box ${c.box} · Row ${c.row}`;
      m.set(k, [...(m.get(k) ?? []), c]);
    }
    return [...m.entries()];
  }, [cards]);
  return (
    <div className="bmap">
      {rows.map(([k, cs]) => (
        <div key={k} className="bmap-row">
          <div className="bmap-label">{k}</div>
          <div className="bmap-cells">
            {cs.map((c) => {
              const cls = c.removed ? "gone" : ["quarantined", "missing_scan"].includes(c.status) ? "q" : c.needs.length || c.status === "review" ? "warn" : "ok";
              return (
                <button
                  key={c.id}
                  className={`cell ${cls} ${c.position % 50 === 1 ? "div" : ""}`}
                  title={`${c.sku} · feed #${c.scan_seq + 1} · ${c.name ?? c.status}`}
                  onClick={() => onOpen(c.id)}
                >
                  {c.position}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

export function CardDrawer({ id, onClose, onReview }: { id: string; onClose: () => void; onReview: (id: string) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["rcard", id], queryFn: () => review.card(id) });
  useEffect(() => {   // keyboard-first: Esc closes the card (milestone 11)
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const [side, setSide] = useState<"front" | "back">("front");
  const [view, setView] = useState<"listing" | "condition" | "original">("listing");
  const [move, setMove] = useState({ box: "", row: "", position: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const d = q.data;
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["rcard", id] });
    qc.invalidateQueries({ queryKey: ["inv"] });
    qc.invalidateQueries({ queryKey: ["layout"] });
  };
  const doMove = async () => {
    try {
      await inventory.move(id, +move.box, +move.row, +move.position);
      setMsg("Moved");
      refresh();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  const doRemove = async (reason: string | null) => {
    try {
      if (reason) await inventory.remove(id, reason);
      else await inventory.restore(id);
      setMsg(reason ? `Marked ${reason}` : "Restored");
      refresh();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  return (
    <div className="drawer-bg" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="row">
          <h3 className="grow">{d?.name ?? "Card"}</h3>
          <button className="btn ghost sm" onClick={onClose}>
            Close
          </button>
        </div>
        {!d && <div className="empty">Loading…</div>}
        {d && (
          <div className="drawer-body">
            <div>
              <div className="seg">
                <button className={side === "front" ? "on" : ""} onClick={() => setSide("front")}>
                  Front
                </button>
                <button className={side === "back" ? "on" : ""} onClick={() => setSide("back")} disabled={!d.has_back}>
                  Back
                </button>
              </div>
              <div className="seg" aria-label="Image view">
                {(["listing", "condition", "original"] as const).map((v) => (
                  <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>
                    {v === "listing" ? "Listing" : v === "condition" ? "Condition" : "Original scan"}
                  </button>
                ))}
              </div>
              <img className="drawer-img" src={view === "original" ? imageUrl(id, side, true) : imageUrl(id, side, false, view)}
                alt={`${side} ${view}`} />
              <div className="dim small img-note">{imageNote(d.image_notes?.[side], d.image_margins_mm?.[side])}</div>
              {d.draft && (
                <>
                  <h4>Listing photos</h4>
                  <div className="row">
                    {(["front", "back"] as const).filter((s) => s === "front" || d.has_back).map((s) => (
                      <a key={s} href={imageUrl(id, s)} target="_blank" rel="noreferrer" title={`${s} listing photo`}>
                        <img className="thumb-img" src={imageUrl(id, s, false, "thumb")} alt={`${s} listing thumbnail`} />
                      </a>
                    ))}
                  </div>
                </>
              )}
            </div>
            <div>
              <table className="kvt">
                <tbody>
                  <tr><td>SKU</td><td className="mono">{d.sku}</td></tr>
                  <tr><td>Location</td><td>Box {d.location.box} · Row {d.location.row} · Pos {d.location.position} · Divider {d.location.divider}{d.location.provisional ? " (recount)" : ""}</td></tr>
                  <tr><td>Batch / feed #</td><td className="mono">{d.batch_id} / {(d.scan_seq ?? 0) + 1}</td></tr>
                  <tr><td>Product</td><td>{d.product ? `${d.product.name} · ${d.product.set} · #${d.product.number}` : "not identified"}</td></tr>
                  <tr><td>Printing</td><td>{d.printing ?? <span className="warn-t">not confirmed</span>}</td></tr>
                  <tr><td>Condition</td><td>{d.condition ?? <span className="warn-t">not reviewed</span>}</td></tr>
                  <tr><td>Identity</td><td>{d.identity_confirmed ? "confirmed by you" : d.levels.exact_product_known ? "automatic" : "unresolved"}</td></tr>
                  <tr><td>Value</td><td>{d.value.known ? `${money(d.value.min)} to ${money(d.value.max)}` : "unknown"} · est. net {money(d.expected_net)}</td></tr>
                  <tr><td>Price</td><td>{d.price_cents ? money(d.price_cents / 100) : "-"}</td></tr>
                  <tr><td>Draft</td><td>{d.draft ? (d.draft.ready ? "ready" : `blocked: ${d.draft.problems.join("; ")}`) : "none"}</td></tr>
                  <tr><td>Publishing approval</td><td>{d.approved ? "approved" : "not approved (separate step)"}</td></tr>
                  <tr><td>eBay</td><td>{d.ebay_status}</td></tr>
                  <tr><td>Pairing</td><td>{d.pair_status}{d.pair_method ? ` (${d.pair_method})` : ""}</td></tr>
                </tbody>
              </table>
              {d.question !== "done" && (
                <button className="btn sm" onClick={() => onReview(id)}>
                  Review this card
                </button>
              )}
              <CardOps id={id} sku={d.sku} approved={d.approved} hasBack={d.has_back} draft={d.draft as Draft | null}
                name={d.name} priceCents={d.price_cents} onChanged={refresh} />
              <h4>Move</h4>
              <div className="row">
                {(["box", "row", "position"] as const).map((k) => (
                  <input key={k} className="sm-in" placeholder={k} value={move[k]} onChange={(e) => setMove({ ...move, [k]: e.target.value })} />
                ))}
                <button className="btn sm ghost" onClick={doMove} disabled={!move.box || !move.row || !move.position}>
                  Move
                </button>
              </div>
              <h4>Remove from storage</h4>
              <div className="row">
                {d.removed ? (
                  <button className="btn sm ghost" onClick={() => doRemove(null)}>
                    Restore to storage
                  </button>
                ) : (
                  ["sold", "lost", "rescan_duplicate", "damaged"].map((r) => (
                    <button key={r} className="btn sm ghost" onClick={() => doRemove(r)}>
                      {r.replace("_", " ")}
                    </button>
                  ))
                )}
              </div>
              {msg && <div className="small dim">{msg}</div>}
              {d.invalidations.length > 0 && (
                <>
                  <h4>Invalidated after changes</h4>
                  <ul className="ev">
                    {d.invalidations.map((v, i) => (
                      <li key={i}>
                        {new Date(v.at * 1000).toLocaleString()}: {v.reason} (cleared {v.cleared.join(", ")})
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}

function imageNote(how: string | null | undefined, margins: Record<string, number> | null | undefined): string {
  if (!how) return "Image derivatives not built yet (identification pending).";
  if (margins) {
    const m = Object.values(margins);
    return `Whole card with ${Math.min(...m).toFixed(1)} to ${Math.max(...m).toFixed(1)} mm of scanner background; pixels unaltered.`;
  }
  if (how.startsWith("whole image")) return "Original scan (the scanner cropped to the card; edges may be trimmed by the scanner).";
  return `Original scan kept: ${how.replace(/^rejected: /, "")}`;
}
