import { useState } from "react";
import { ops } from "./ops";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { workspace } from "./api";
import { ACTION_LABELS, DEFAULT_KEYS, INSPECTOR_DEFAULTS, INSPECTOR_LABELS, eventKey, keyLabel, loadInspectorKeys, loadKeys, saveInspectorKeys, saveKeys } from "./keys";

export function SettingsPanel() {
  return (
    <div className="settings">
      <AiSettings />
      <ProfileSettings />
      <RoutingSettings />
      <EconomicsSettings />
      <StorageSettings />
      <ShortcutSettings />
    </div>
  );
}

function AiSettings() {
  const qc = useQueryClient();
  const p = useQuery({ queryKey: ["proc"], queryFn: workspace.processing });
  const ai = useQuery({ queryKey: ["ai"], queryFn: workspace.ai, refetchInterval: 10_000 });
  const set = async (mode: string) => {
    await workspace.setMode(mode);
    qc.invalidateQueries({ queryKey: ["proc"] });
    qc.invalidateQueries({ queryKey: ["ai"] });
  };
  return (
    <section className="box">
      <h4>Local AI and processing mode</h4>
      <div className="modes">
        {(p.data?.modes ?? []).map((m) => (
          <label key={m.id} className={`mode ${p.data?.mode === m.id ? "on" : ""}`}>
            <input type="radio" name="mode" checked={p.data?.mode === m.id} onChange={() => set(m.id)} />
            <b>{m.id[0].toUpperCase() + m.id.slice(1)}</b>
            <span className="dim small">{m.help}</span>
          </label>
        ))}
      </div>
      <p className="dim small">Every mode uses the same acceptance rules; modes only change how much evidence is gathered per card.</p>
      {ai.data && (
        <table className="kvt">
          <tbody>
            <tr>
              <td>Ollama</td>
              <td>{ai.data.ollama.ok ? "running on 127.0.0.1" : `unreachable (${ai.data.ollama.error})`}</td>
            </tr>
            {Object.entries(ai.data.models).map(([role, m]) => (
              <tr key={role}>
                <td>{role === "reader" ? "Reader / first chooser" : "Escalation chooser"}</td>
                <td>
                  <span className="mono">{m.name}</span> · {m.installed ? "installed" : "missing"}
                  {m.loaded ? ` · loaded (${m.loaded.size_gb} GB)` : ""}
                </td>
              </tr>
            ))}
            <tr>
              <td>Loaded models (all apps)</td>
              <td>{ai.data.ollama.loaded.map((m) => `${m.name} ${m.size_gb} GB`).join(", ") || "none"}</td>
            </tr>
            <tr>
              <td>Recognizer</td>
              <td>{ai.data.recognizer_running ? "running" : "not running (processing disabled)"}</td>
            </tr>
            <tr>
              <td>Cloud inference</td>
              <td>{ai.data.cloud.enabled ? "ENABLED" : "disabled"} · ${ai.data.cloud.spend_usd.toFixed(2)} spent</td>
            </tr>
          </tbody>
        </table>
      )}
    </section>
  );
}

function ProfileSettings() {
  const qc = useQueryClient();
  const p = useQuery({ queryKey: ["profile"], queryFn: workspace.profile });
  const toggle = async (v: boolean) => {
    if (!v && !window.confirm("Include World Championship Deck products as candidates again?")) return;
    await workspace.setProfile({ exclude_world_championship: v });
    qc.invalidateQueries({ queryKey: ["profile"] });
  };
  return (
    <section className="box">
      <h4>Collection profile</h4>
      <label className="toggle">
        <input type="checkbox" checked={!!p.data?.exclude_world_championship} onChange={(e) => toggle(e.target.checked)} />
        <span>
          <b>Exclude World Championship Deck cards</b>
          <br />
          <span className="dim small">Owner-confirmed: the collection has none. Applies to the next card identified.</span>
        </span>
      </label>
      <p className="dim small">{p.data?.note}</p>
    </section>
  );
}

const ECON_LABELS: Record<string, string> = {
  high_value_usd: "High-value review from",
  bulk_max_usd: "Bulk consideration below",
  min_listing_net_usd: "Minimum net proceeds per listing",
  condition_inspection_usd: "Extra condition inspection from",
  grading_usd: "Potential grading candidate from",
  manual_pricing_usd: "Manual pricing review from",
  unknown_value_usd: "Priority assumed when value is unknown",
};

const ROUTING_LABELS: Record<string, string> = {
  bulk_below_usd: "Automatic bulk below ($)",
  lot_below_usd: "Lot consideration below ($)",
  individual_below_usd: "Individual listing (if profitable) below ($)",
  detailed_review_from_usd: "Mandatory detailed review from ($)",
  min_individual_net_usd: "Minimum expected net for an individual listing ($)",
  bulk_value_per_card_usd: "Bulk realizable value per card ($, estimate)",
  lot_realization: "Lot realization (share of reference value, 0 to 1)",
};

function RoutingSettings() {
  const qc = useQueryClient();
  const r = useQuery({ queryKey: ["routing"], queryFn: ops.routing });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const nums = Object.entries(r.data ?? {}).filter(([, v]) => typeof v === "number") as [string, number][];
  const save = async () => {
    try {
      await ops.setRouting(Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, parseFloat(v)])));
      setDraft({});
      setMsg("Saved. Apply to existing cards to re-route them.");
      qc.invalidateQueries({ queryKey: ["routing"] });
    } catch (err) {
      setMsg((err as Error).message);
    }
  };
  const apply = async () => {
    try {
      const x = await ops.applyRouting();
      setMsg(`${x.queued} cards queued for re-pricing and routing`);
    } catch (err) {
      setMsg((err as Error).message);
    }
  };
  return (
    <section className="box">
      <h4>Inventory routing (USD, TCGplayer market reference)</h4>
      <p className="dim small">
        Cards with an unresolved identity, an unknown finish that could be valuable, or no reliable price are never bulked
        automatically. Confirmed reverse holos stay bulk (collection profile). Bulk and lot cards keep their record and photos and
        need no individual condition review unless you ask for one.
      </p>
      <div className="form-grid">
        {nums.map(([k, v]) => (
          <label key={k}>
            <span>{ROUTING_LABELS[k] ?? k}</span>
            <input type="number" step="0.01" min="0" value={draft[k] ?? String(v)} onChange={(ev) => setDraft({ ...draft, [k]: ev.target.value })} />
          </label>
        ))}
      </div>
      <div className="row">
        <button className="btn sm" disabled={!Object.keys(draft).length} onClick={save}>Save</button>
        <button className="btn sm ghost" onClick={apply}>Apply to existing cards</button>
        {msg && <span className="dim small">{msg}</span>}
      </div>
    </section>
  );
}

function EconomicsSettings() {
  const qc = useQueryClient();
  const e = useQuery({ queryKey: ["econ"], queryFn: workspace.economics });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const save = async () => {
    try {
      const body = Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, parseFloat(v)]));
      await workspace.setEconomics(body);
      setDraft({});
      setMsg("Saved");
      qc.invalidateQueries({ queryKey: ["econ"] });
    } catch (err) {
      setMsg((err as Error).message);
    }
  };
  return (
    <section className="box">
      <h4>Review economics (USD, TCGplayer market reference)</h4>
      <div className="form-grid">
        {Object.entries(e.data ?? {}).map(([k, v]) => (
          <label key={k}>
            <span>{ECON_LABELS[k] ?? k}</span>
            <input type="number" step="0.01" min="0" value={draft[k] ?? String(v)} onChange={(ev) => setDraft({ ...draft, [k]: ev.target.value })} />
          </label>
        ))}
      </div>
      <div className="row">
        <button className="btn sm" disabled={!Object.keys(draft).length} onClick={save}>
          Save
        </button>
        {msg && <span className="dim small">{msg}</span>}
      </div>
    </section>
  );
}

function StorageSettings() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["storage"], queryFn: workspace.storage });
  const [lay, setLay] = useState<Record<string, string>>({});
  const [slot, setSlot] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const save = async () => {
    try {
      const layout = Object.keys(lay).length ? Object.fromEntries(Object.entries(lay).map(([k, v]) => [k, k === "sku_prefix" ? v : +v])) : undefined;
      const next_slot = Object.keys(slot).length ? { ...s.data?.next_slot, ...Object.fromEntries(Object.entries(slot).map(([k, v]) => [k, +v])) } : undefined;
      await workspace.setStorage({ layout, next_slot });
      setLay({});
      setSlot({});
      setMsg("Saved");
      qc.invalidateQueries({ queryKey: ["storage"] });
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  if (!s.data) return null;
  return (
    <section className="box">
      <h4>Physical storage</h4>
      <div className="form-grid">
        {Object.entries(s.data.layout).map(([k, v]) => (
          <label key={k}>
            <span>{k.replace(/_/g, " ")}</span>
            <input value={lay[k] ?? String(v)} onChange={(e) => setLay({ ...lay, [k]: e.target.value })} />
          </label>
        ))}
        {Object.entries(s.data.next_slot).map(([k, v]) => (
          <label key={k}>
            <span>next {k}</span>
            <input type="number" min="1" value={slot[k] ?? String(v)} onChange={(e) => setSlot({ ...slot, [k]: e.target.value })} />
          </label>
        ))}
      </div>
      <p className="dim small">The next slot can only move forward, so a slot that already holds a card is never assigned again.</p>
      <div className="row">
        <button className="btn sm" disabled={!Object.keys(lay).length && !Object.keys(slot).length} onClick={save}>
          Save
        </button>
        {msg && <span className="dim small">{msg}</span>}
      </div>
    </section>
  );
}

function ShortcutSettings() {
  return (
    <>
      <KeyEditor title="Review shortcuts" note="Single keys so each can be mapped to a Razer Naga button or a Stream Deck key. Click a key to change it."
        labels={ACTION_LABELS} defaults={DEFAULT_KEYS} load={loadKeys} save={saveKeys} />
      <KeyEditor title="Centering inspector shortcuts" note="Inside the centering inspector (opened with the centering key in Review and Grading). Arrow keys move the selected guide by 1 scan pixel (Shift 10, Alt 0.1) or pan; Esc closes."
        labels={INSPECTOR_LABELS} defaults={INSPECTOR_DEFAULTS} load={loadInspectorKeys} save={saveInspectorKeys} />
    </>
  );
}

function KeyEditor<T extends string>({ title, note, labels, defaults, load, save }: {
  title: string; note: string; labels: Record<T, string>; defaults: Record<T, string>;
  load: () => Record<T, string>; save: (k: Record<T, string>) => void;
}) {
  const [keys, setKeys] = useState(load);
  const [listening, setListening] = useState<T | null>(null);
  const capture = (a: T) => {
    setListening(a);
    const on = (e: KeyboardEvent) => {
      e.preventDefault();
      if (e.key !== "Escape") {
        const k = { ...keys, [a]: eventKey(e) };
        setKeys(k);
        save(k);
      }
      setListening(null);
      window.removeEventListener("keydown", on, true);
    };
    window.addEventListener("keydown", on, true);
  };
  const vals = Object.values(keys) as string[];
  const dupes = new Set(vals.filter((v, i, arr) => arr.indexOf(v) !== i));
  return (
    <section className="box span2">
      <h4>{title}</h4>
      <p className="dim small">{note}</p>
      <div className="keys">
        {(Object.keys(labels) as T[]).map((a) => (
          <div key={a} className="keyrow">
            <span>{labels[a]}</span>
            <button className={`keybtn ${dupes.has(keys[a]) ? "dupe" : ""}`} onClick={() => capture(a)}>
              {listening === a ? "press a key…" : keyLabel(keys[a])}
            </button>
          </div>
        ))}
      </div>
      <button
        className="btn sm ghost"
        onClick={() => {
          setKeys({ ...defaults });
          save({ ...defaults });
        }}
      >
        Reset to defaults
      </button>
    </section>
  );
}
