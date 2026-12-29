import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DraftPreview } from "./Drafts";
import { ops } from "./ops";
import type { Draft, DraftRow } from "./ops";

// Card drawer actions: why the card is blocked, pairing correction, reprocessing, approval and
// the draft preview.

interface Props {
  id: string;
  sku: string | null;
  approved: boolean;
  hasBack: boolean;
  draft: Draft | null;
  name: string | null;
  priceCents: number | null;
  onChanged: () => void;
}

export function CardOps({ id, sku, approved, hasBack, draft, name, priceCents, onChanged }: Props) {
  const qc = useQueryClient();
  const b = useQuery({ queryKey: ["blockers", id], queryFn: () => ops.blockers(id), refetchInterval: 10_000 });
  const [msg, setMsg] = useState("");
  const [swapAsk, setSwapAsk] = useState(false);
  const [showDraft, setShowDraft] = useState(false);
  const done = (m: string) => {
    setMsg(m);
    qc.invalidateQueries({ queryKey: ["blockers", id] });
    qc.invalidateQueries({ queryKey: ["drafts"] });
    qc.invalidateQueries({ queryKey: ["batches"] });
    onChanged();
  };
  const safely = async (f: () => Promise<string>) => {
    try {
      done(await f());
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  const row: DraftRow = {
    id, sku, batch_id: null, scan_seq: null, state: approved ? "approved" : draft?.ready ? "ready" : "blocked",
    name, set: null, number: null, condition: draft?.condition ?? null, price_cents: priceCents, expected_net: null,
    recommendation: null, draft, blockers: b.data ?? [],
  };
  return (
    <div className="cardops">
      <h4>Status</h4>
      {(b.data ?? []).length === 0 ? (
        <div className="ok-t small">{approved ? "Approved for publishing (a separate step)" : "Nothing blocking"}</div>
      ) : (
        <ul className="blockers small">
          {b.data!.map((x, i) => (
            <li key={i}><span className="dim">{x.stage}:</span> {x.reason}{x.action ? <span className="dim"> ({x.action})</span> : null}</li>
          ))}
        </ul>
      )}
      <div className="row wrap">
        {draft?.ready && !approved && (
          <button className="btn sm" onClick={() => safely(async () => {
            const r = await ops.approve([id], true);
            return r.changed.length ? "Approved" : `Refused: ${(r.refused[id] ?? []).join("; ")}`;
          })}>Approve draft</button>
        )}
        {approved && (
          <button className="btn sm ghost" onClick={() => safely(async () => { await ops.approve([id], false); return "Unapproved"; })}>Unapprove</button>
        )}
        <button className="btn sm ghost" onClick={() => setShowDraft((s) => !s)}>{showDraft ? "Hide draft" : "Draft preview"}</button>
        <button className="btn sm ghost" title="Thorough second pass on this card (same record)"
          onClick={() => safely(async () => {
            const r = await ops.reprocess([id], "second_pass");
            return r.queued.length ? "Second pass queued" : `Not queued: ${r.skipped[id]}`;
          })}>Second pass</button>
        <button className="btn sm ghost" title="Identify again from the start"
          onClick={() => safely(async () => {
            const r = await ops.reprocess([id], "full");
            return r.queued.length ? "Identification queued" : `Not queued: ${r.skipped[id]}`;
          })}>Identify again</button>
        <button className="btn sm ghost" title="Condition suggestion from the scans (also for bulk or lot cards)"
          onClick={() => safely(async () => {
            const r = await ops.assessCondition(id);
            return r.queued ? "Condition assessment queued" : "Already queued";
          })}>Assess condition</button>
        {hasBack && <button className="btn sm ghost" onClick={() => setSwapAsk(true)}>Swap front and back…</button>}
      </div>
      {swapAsk && (
        <div className="confirm-inline small">
          Swap the front and back images of {sku}? The card is identified again and its price, draft and approval are
          cleared. <button className="btn sm" onClick={() => { setSwapAsk(false); safely(async () => { await ops.swap(id); return "Swapped; identifying again"; }); }}>Swap</button>{" "}
          <button className="btn sm ghost" onClick={() => setSwapAsk(false)}>Cancel</button>
        </div>
      )}
      {msg && <div className="toast-inline">{msg}</div>}
      {showDraft && <DraftPreview r={row} />}
    </div>
  );
}
