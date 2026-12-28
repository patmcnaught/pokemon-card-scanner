/**
 * eBay Publish Panel
 *
 * Component for publishing Pokemon cards to eBay.
 */

import { useState } from "react";
import type { Session } from "../types";
import {
  approveCards,
  checkEbayHealth,
  previewPublish,
  publishCards,
  subscribeToEbayPublish,
  type EbayHealthCheck,
  type EbayPublishProgress,
  type PublishPreview,
} from "../api";

interface EbayPublishPanelProps {
  session: Pick<Session, "id" | "cards">;
  onPublishComplete: () => void;
}

interface PublishError {
  card_id: string;
  error: string;
}

interface PublishResultView {
  total: number;
  published: number;
  failed: number;
  skipped: number;
  errors: PublishError[];
}

// Publishing flow: select cards -> approve -> confirmation screen (preview) ->
// POST publish with the explicit selection -> read-only progress stream.
export function EbayPublishPanel({ session, onPublishComplete }: EbayPublishPanelProps) {
  const [healthCheck, setHealthCheck] = useState<EbayHealthCheck | null>(null);
  const [checkingHealth, setCheckingHealth] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [progress, setProgress] = useState<EbayPublishProgress | null>(null);
  const [result, setResult] = useState<PublishResultView | null>(null);
  const [showErrors, setShowErrors] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<PublishPreview | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  // Candidates: matched, priced, not yet listed. Approval is explicit per card.
  const candidates = session.cards.filter(
    (card) =>
      card.status === "matched" &&
      !!card.price_cents &&
      card.price_cents > 0 &&
      !["published", "publishing"].includes(card.ebay_status)
  );
  const selectedIds = candidates.filter((c) => selected.has(c.id)).map((c) => c.id);

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };

  const handleHealthCheck = async () => {
    setCheckingHealth(true);
    try {
      setHealthCheck(await checkEbayHealth());
    } catch (error) {
      console.error("Health check failed:", error);
      setHealthCheck({ configured: false, errors: ["Failed to check eBay configuration"], warnings: [] });
    } finally {
      setCheckingHealth(false);
    }
  };

  const handleApprove = async (approved: boolean) => {
    const r = await approveCards(session.id, selectedIds, approved);
    const refused = Object.entries(r.refused);
    setMessage(
      `${r.changed.length} card(s) ${approved ? "approved" : "unapproved"}` +
        (refused.length ? `; refused: ${refused.map(([id, why]) => `${id} (${why.join(", ")})`).join("; ")}` : "")
    );
    onPublishComplete(); // reload session so approval state shows
  };

  const handlePreview = async () => {
    setMessage(null);
    setPreview(await previewPublish(session.id, selectedIds));
  };

  const handleConfirmPublish = async () => {
    if (!preview) return;
    const ids = preview.cards.filter((c) => c.problems.length === 0).map((c) => c.card_id);
    setPublishing(true);
    setProgress(null);
    setResult(null);
    try {
      await publishCards(session.id, ids, preview.environment);
    } catch (e) {
      setPublishing(false);
      setMessage(`Publish refused: ${(e as Error).message}`);
      return;
    }
    setPreview(null);
    subscribeToEbayPublish(session.id, (event) => {
      if (event.type === "progress") {
        setProgress(event.data as EbayPublishProgress);
      } else if (event.type === "complete") {
        setResult(event.data as PublishResultView);
        setPublishing(false);
        onPublishComplete();
      } else if (event.type === "error") {
        setPublishing(false);
        const err = (event.data as { error?: string }).error || "Unknown error";
        setResult({ total: 0, published: 0, failed: 1, skipped: 0, errors: [{ card_id: "-", error: err }] });
      }
    });
  };

  const getProgressPercentage = () => {
    if (!progress || progress.total === 0) return 0;
    return Math.round((progress.current / progress.total) * 100);
  };

  const getStageLabel = (stage: string) => {
    const labels: Record<string, string> = {
      uploading: "Uploading Images",
      inventory: "Creating Inventory",
      offers: "Creating Offers",
      publishing: "Publishing Listings",
      complete: "Complete",
    };
    return labels[stage] || stage;
  };

  return (
    <div className="ebay-publish-panel">
      <div className="panel-header">
        <h2>eBay Listing</h2>
        {!healthCheck && (
          <button
            onClick={handleHealthCheck}
            disabled={checkingHealth}
            className="btn-secondary"
          >
            {checkingHealth ? "Checking..." : "Check Configuration"}
          </button>
        )}
      </div>

      {healthCheck && !healthCheck.configured && (
        <div className="alert alert-error">
          <h3>eBay Not Configured</h3>
          <ul>
            {healthCheck.errors.map((error, idx) => (
              <li key={idx}>{error}</li>
            ))}
          </ul>
        </div>
      )}

      {healthCheck && healthCheck.configured && (
        <div className="alert alert-success">
          <h3>eBay Ready</h3>
          <p>eBay integration is properly configured.</p>
          {healthCheck.warnings.length > 0 && (
            <ul>
              {healthCheck.warnings.map((warning, idx) => (
                <li key={idx}>{warning}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {message && <div className="alert">{message}</div>}

      {candidates.length > 0 && !preview && (
        <div className="publish-section">
          <ul className="publish-select">
            {candidates.map((card) => (
              <li key={card.id}>
                <label>
                  <input type="checkbox" checked={selected.has(card.id)} onChange={() => toggle(card.id)} />{" "}
                  {card.identification?.name ?? card.filename} {card.identification?.number ?? ""} ·{" "}
                  ${((card.price_cents ?? 0) / 100).toFixed(2)} · {card.condition} ·{" "}
                  {card.approved ? "approved" : "not approved"}
                  {card.pair_status !== "paired" ? ` · back image: ${card.pair_status}` : ""}
                </label>
              </li>
            ))}
          </ul>
          <div className="publish-info">
            <p>
              <strong>{selectedIds.length}</strong> of {candidates.length} selected
            </p>
          </div>
          <button onClick={() => setSelected(new Set(candidates.map((c) => c.id)))} className="btn-secondary">
            Select all
          </button>{" "}
          <button onClick={() => handleApprove(true)} disabled={!selectedIds.length} className="btn-secondary">
            Approve selected
          </button>{" "}
          <button onClick={() => handleApprove(false)} disabled={!selectedIds.length} className="btn-secondary">
            Unapprove
          </button>{" "}
          <button
            onClick={handlePreview}
            disabled={publishing || !healthCheck?.configured || !selectedIds.length}
            className="btn-primary publish-btn"
          >
            Review and publish...
          </button>
        </div>
      )}

      {preview && (
        <div className="publish-section confirm-section">
          <h3>
            Confirm: publish {preview.publishable} listing(s) to eBay{" "}
            {preview.environment === "production" ? "PRODUCTION (live)" : "sandbox"}
          </h3>
          <p>
            Total price ${preview.total_price.toFixed(2)} · estimated fees ${preview.estimated_fees.toFixed(2)} (
            {preview.fee_assumptions})
          </p>
          <ul className="publish-select">
            {preview.cards.map((c) => (
              <li key={c.card_id}>
                {c.title ?? c.card_id} · ${((c.price_cents ?? 0) / 100).toFixed(2)}
                {c.problems.length > 0 ? ` · BLOCKED: ${c.problems.join("; ")}` : ` · net est. $${c.net_before_shipping_and_supplies?.toFixed(2)}`}
              </li>
            ))}
          </ul>
          <button onClick={() => setPreview(null)} className="btn-secondary">
            Cancel
          </button>{" "}
          <button
            onClick={handleConfirmPublish}
            disabled={publishing || preview.publishable === 0 || preview.blocked > 0}
            className="btn-primary publish-btn"
          >
            {preview.blocked > 0
              ? "Remove or fix blocked cards first"
              : `Publish ${preview.publishable} to ${preview.environment}`}
          </button>
        </div>
      )}

      {publishing && progress && (
        <div className="progress-section">
          <div className="progress-header">
            <span className="stage-label">{getStageLabel(progress.stage)}</span>
            <span className="progress-count">
              {progress.current} / {progress.total}
            </span>
          </div>
          <div className="progress-bar">
            <div
              className="progress-fill"
              style={{ width: `${getProgressPercentage()}%` }}
            />
          </div>
          {progress.message && <p className="progress-message">{progress.message}</p>}
        </div>
      )}

      {result && (
        <div className="result-section">
          <h3>Publishing Complete</h3>
          <div className="result-stats">
            <div className="stat">
              <span className="stat-label">Total:</span>
              <span className="stat-value">{result.total}</span>
            </div>
            <div className="stat success">
              <span className="stat-label">Published:</span>
              <span className="stat-value">{result.published}</span>
            </div>
            {result.failed > 0 && (
              <div className="stat error">
                <span className="stat-label">Failed:</span>
                <span className="stat-value">{result.failed}</span>
              </div>
            )}
            {result.skipped > 0 && (
              <div className="stat">
                <span className="stat-label">Skipped:</span>
                <span className="stat-value">{result.skipped}</span>
              </div>
            )}
          </div>

          {result.errors && result.errors.length > 0 && (
            <div className="errors-section">
              <button
                onClick={() => setShowErrors(!showErrors)}
                className="btn-link"
              >
                {showErrors ? "Hide" : "Show"} Errors ({result.errors.length})
              </button>
              {showErrors && (
                <ul className="error-list">
                  {result.errors.map((error, idx) => (
                    <li key={idx}>
                      <strong>Card {error.card_id}:</strong> {error.error}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      <style>{`
        .ebay-publish-panel {
          background: linear-gradient(135deg, #1a1d2e 0%, #16213e 100%);
          border: 1px solid #2a3f5f;
          border-radius: 12px;
          padding: 2rem;
          margin-top: 2rem;
          font-family: 'Space Grotesk', monospace;
        }

        .panel-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 1.5rem;
        }

        .panel-header h2 {
          color: #ffd700;
          margin: 0;
          font-size: 1.5rem;
        }

        .btn-secondary, .btn-primary, .btn-link {
          padding: 0.5rem 1rem;
          border-radius: 6px;
          font-family: 'Space Grotesk', monospace;
          font-weight: 500;
          cursor: pointer;
          transition: all 0.2s;
          border: none;
        }

        .btn-secondary {
          background: #2a3f5f;
          color: #fff;
        }

        .btn-secondary:hover:not(:disabled) {
          background: #3a5f8f;
        }

        .btn-primary {
          background: linear-gradient(135deg, #ffd700 0%, #ffed4e 100%);
          color: #000;
          font-weight: 600;
        }

        .btn-primary:hover:not(:disabled) {
          transform: translateY(-2px);
          box-shadow: 0 4px 12px rgba(255, 215, 0, 0.3);
        }

        .btn-primary:disabled, .btn-secondary:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .btn-link {
          background: transparent;
          color: #ffd700;
          padding: 0.25rem 0;
          text-decoration: underline;
        }

        .btn-link:hover {
          color: #ffed4e;
        }

        .alert {
          padding: 1rem;
          border-radius: 8px;
          margin-bottom: 1rem;
        }

        .alert-error {
          background: rgba(220, 53, 69, 0.1);
          border: 1px solid #dc3545;
          color: #ff6b6b;
        }

        .alert-success {
          background: rgba(40, 167, 69, 0.1);
          border: 1px solid #28a745;
          color: #51cf66;
        }

        .alert h3 {
          margin: 0 0 0.5rem 0;
          font-size: 1.1rem;
        }

        .alert ul {
          margin: 0.5rem 0 0 1.5rem;
          padding: 0;
        }

        .publish-section {
          margin: 1.5rem 0;
        }

        .publish-info {
          margin-bottom: 1rem;
          color: #e0e0e0;
        }

        .publish-btn {
          width: 100%;
          padding: 1rem;
          font-size: 1.1rem;
        }

        .progress-section {
          margin: 2rem 0;
        }

        .progress-header {
          display: flex;
          justify-content: space-between;
          margin-bottom: 0.5rem;
          color: #e0e0e0;
        }

        .stage-label {
          font-weight: 600;
        }

        .progress-count {
          color: #ffd700;
        }

        .progress-bar {
          width: 100%;
          height: 24px;
          background: rgba(42, 63, 95, 0.5);
          border-radius: 12px;
          overflow: hidden;
        }

        .progress-fill {
          height: 100%;
          background: linear-gradient(90deg, #ffd700 0%, #ffed4e 100%);
          transition: width 0.3s ease;
        }

        .progress-message {
          margin-top: 0.5rem;
          color: #a0a0a0;
          font-size: 0.9rem;
        }

        .result-section {
          margin-top: 2rem;
          padding: 1.5rem;
          background: rgba(42, 63, 95, 0.3);
          border-radius: 8px;
        }

        .result-section h3 {
          color: #ffd700;
          margin: 0 0 1rem 0;
        }

        .result-stats {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
          gap: 1rem;
          margin-bottom: 1rem;
        }

        .stat {
          display: flex;
          justify-content: space-between;
          padding: 0.75rem;
          background: rgba(26, 29, 46, 0.5);
          border-radius: 6px;
        }

        .stat.success {
          border-left: 3px solid #28a745;
        }

        .stat.error {
          border-left: 3px solid #dc3545;
        }

        .stat-label {
          color: #a0a0a0;
        }

        .stat-value {
          color: #fff;
          font-weight: 600;
        }

        .errors-section {
          margin-top: 1rem;
          padding-top: 1rem;
          border-top: 1px solid #2a3f5f;
        }

        .error-list {
          margin: 1rem 0 0 0;
          padding: 0;
          list-style: none;
        }

        .error-list li {
          padding: 0.5rem;
          margin-bottom: 0.5rem;
          background: rgba(220, 53, 69, 0.1);
          border-left: 3px solid #dc3545;
          border-radius: 4px;
          color: #ff6b6b;
          font-size: 0.9rem;
        }

        .error-list strong {
          color: #fff;
        }
      `}</style>
    </div>
  );
}
