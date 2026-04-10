import { useState, useCallback } from "react";
import { QueryClient, QueryClientProvider, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";
import type { Session, Card, Condition } from "./types";
import { CONDITION_LABELS, VARIANT_LABELS } from "./types";
import "./App.css";

const queryClient = new QueryClient();

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <div className="app">
        <header>
          <h1>Pokemon Card Scanner</h1>
        </header>
        <main>
          <Scanner />
        </main>
      </div>
    </QueryClientProvider>
  );
}

type View = "select" | "processing" | "review";

function Scanner() {
  const [view, setView] = useState<View>("select");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [processingStatus, setProcessingStatus] = useState<{
    current: number;
    total: number;
    currentCard?: string;
  }>({ current: 0, total: 0 });

  const queryClient = useQueryClient();

  const { data: session, refetch: refetchSession } = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => (sessionId ? api.getSession(sessionId) : null),
    enabled: !!sessionId,
    refetchInterval: view === "processing" ? 1000 : false,
  });

  const createSessionMutation = useMutation({
    mutationFn: (folder: string) => api.createSession(folder),
    onSuccess: (data) => {
      setSessionId(data.session_id);
      setProcessingStatus({ current: 0, total: data.total });
      setView("processing");
      startProcessing(data.session_id, data.total);
    },
  });

  const startProcessing = useCallback((sid: string, _total: number) => {
    const cleanup = api.subscribeToProcessing(sid, (event) => {
      if (event.type === "processing") {
        const data = event.data as { card_id: string; filename: string };
        setProcessingStatus((prev) => ({
          ...prev,
          current: prev.current + 1,
          currentCard: data.filename,
        }));
      } else if (event.type === "complete") {
        queryClient.invalidateQueries({ queryKey: ["session", sid] });
      } else if (event.type === "done") {
        setView("review");
        refetchSession();
      } else if (event.type === "error") {
        console.error("Processing error:", event.data);
      }
    });

    // Start processing
    api.processSession(sid).catch(console.error);

    return cleanup;
  }, [queryClient, refetchSession]);

  const handleFolderSubmit = (folder: string) => {
    createSessionMutation.mutate(folder);
  };

  const handleNewSession = () => {
    setSessionId(null);
    setView("select");
    setProcessingStatus({ current: 0, total: 0 });
  };

  return (
    <div className="scanner">
      {view === "select" && (
        <FolderSelect
          onSubmit={handleFolderSubmit}
          isLoading={createSessionMutation.isPending}
          error={createSessionMutation.error?.message}
        />
      )}

      {view === "processing" && (
        <ProcessingView
          current={processingStatus.current}
          total={processingStatus.total}
          currentCard={processingStatus.currentCard}
        />
      )}

      {view === "review" && session && (
        <ReviewView
          session={session}
          onNewSession={handleNewSession}
        />
      )}
    </div>
  );
}

// Folder Selection Component
function FolderSelect({
  onSubmit,
  isLoading,
  error,
}: {
  onSubmit: (folder: string) => void;
  isLoading: boolean;
  error?: string;
}) {
  const [folder, setFolder] = useState("/srv/scans");
  const [scannerScanning, setScannerScanning] = useState(false);
  const [scanCount, setScanCount] = useState(0);

  const { data: scannerStatus } = useQuery({
    queryKey: ["scanner-status"],
    queryFn: api.getScannerStatus,
    refetchInterval: 5000,
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (folder.trim()) {
      onSubmit(folder.trim());
    }
  };

  const handleScan = async () => {
    setScannerScanning(true);
    setScanCount(0);

    try {
      const eventSource = new EventSource("/api/scanner/scan");

      eventSource.addEventListener("scanned", (e) => {
        const data = JSON.parse(e.data);
        setScanCount(data.index);
      });

      eventSource.addEventListener("complete", (e) => {
        const data = JSON.parse(e.data);
        eventSource.close();
        setScannerScanning(false);
        // Use the scanner output directory
        fetch("/api/scanner/output-dir")
          .then(r => r.json())
          .then(d => {
            setFolder(d.output_dir);
            if (data.total > 0) {
              onSubmit(d.output_dir);
            }
          });
      });

      eventSource.addEventListener("error", (e) => {
        console.error("Scan error:", e);
        eventSource.close();
        setScannerScanning(false);
      });

      eventSource.onerror = () => {
        eventSource.close();
        setScannerScanning(false);
      };
    } catch (err) {
      console.error("Failed to start scan:", err);
      setScannerScanning(false);
    }
  };

  return (
    <div className="folder-select">
      <h2>Pokemon Card Scanner</h2>

      {/* Scanner Section */}
      <div className="scanner-section">
        <h3>Scan Cards</h3>
        {scannerStatus?.ready ? (
          <div className="scanner-ready">
            <p className="scanner-status success">Scanner ready: {scannerStatus.device}</p>
            <button
              onClick={handleScan}
              disabled={scannerScanning}
              className="scan-button"
            >
              {scannerScanning ? `Scanning... (${scanCount} cards)` : "Start Scanning"}
            </button>
            <p className="hint">Load cards in the ADF and click to scan</p>
          </div>
        ) : (
          <p className="scanner-status warning">
            {scannerStatus?.error || "Scanner not detected"}
          </p>
        )}
      </div>

      <div className="divider">
        <span>OR</span>
      </div>

      {/* Folder Section */}
      <div className="folder-section">
        <h3>Process Existing Scans</h3>
        <form onSubmit={handleSubmit}>
          <input
            type="text"
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            placeholder="/path/to/scans"
            disabled={isLoading}
          />
          <button type="submit" disabled={isLoading || !folder.trim()}>
            {isLoading ? "Loading..." : "Process Folder"}
          </button>
        </form>
      </div>

      {error && <p className="error">{error}</p>}
    </div>
  );
}

// Processing View Component
function ProcessingView({
  current,
  total,
  currentCard,
}: {
  current: number;
  total: number;
  currentCard?: string;
}) {
  const percent = total > 0 ? Math.round((current / total) * 100) : 0;

  return (
    <div className="processing-view">
      <h2>Processing Cards</h2>
      <div className="progress-bar">
        <div className="progress-fill" style={{ width: `${percent}%` }} />
      </div>
      <p className="progress-text">
        {current} / {total} cards ({percent}%)
      </p>
      {currentCard && <p className="current-card">Processing: {currentCard}</p>}
    </div>
  );
}

// Review View Component
function ReviewView({
  session,
  onNewSession,
}: {
  session: Session;
  onNewSession: () => void;
}) {
  const queryClient = useQueryClient();

  const bulkUpdateMutation = useMutation({
    mutationFn: (updates: { condition?: Condition; price_percent?: number }) =>
      api.bulkUpdate(session.id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", session.id] });
    },
  });

  const mergeMutation = useMutation({
    mutationFn: () => api.mergeDuplicates(session.id),
    onSuccess: (data) => {
      alert(`Merged ${data.merged} duplicate cards. ${data.remaining} cards remaining.`);
      queryClient.invalidateQueries({ queryKey: ["session", session.id] });
    },
  });

  const matchedCards = session.cards.filter((c) => c.status === "matched");
  const reviewCards = session.cards.filter((c) => c.status === "review");
  const errorCards = session.cards.filter((c) => c.status === "error");

  return (
    <div className="review-view">
      <div className="review-header">
        <h2>Review Cards</h2>
        <div className="stats">
          <span className="stat matched">{matchedCards.length} matched</span>
          <span className="stat review">{reviewCards.length} needs review</span>
          <span className="stat error">{errorCards.length} errors</span>
        </div>
      </div>

      <BulkBar
        onSetCondition={(c) => bulkUpdateMutation.mutate({ condition: c })}
        onSetPricePercent={(p) => bulkUpdateMutation.mutate({ price_percent: p })}
        onMergeDuplicates={() => mergeMutation.mutate()}
        isLoading={bulkUpdateMutation.isPending || mergeMutation.isPending}
      />

      <div className="card-grid">
        {session.cards.map((card) => (
          <CardItem key={card.id} card={card} sessionId={session.id} />
        ))}
      </div>

      <div className="export-bar">
        <button onClick={onNewSession} className="secondary">
          New Session
        </button>
        <a
          href={api.getExportUrl(session.id)}
          download={`tcgplayer-${session.id}.csv`}
          className="button primary"
        >
          Export CSV ({matchedCards.length} cards)
        </a>
      </div>
    </div>
  );
}

// Bulk Action Bar
function BulkBar({
  onSetCondition,
  onSetPricePercent,
  onMergeDuplicates,
  isLoading,
}: {
  onSetCondition: (c: Condition) => void;
  onSetPricePercent: (p: number) => void;
  onMergeDuplicates: () => void;
  isLoading: boolean;
}) {
  return (
    <div className="bulk-bar">
      <div className="bulk-group">
        <label>Set All Condition:</label>
        <select
          onChange={(e) => onSetCondition(e.target.value as Condition)}
          disabled={isLoading}
          defaultValue=""
        >
          <option value="" disabled>Select...</option>
          {(Object.keys(CONDITION_LABELS) as Condition[]).map((c) => (
            <option key={c} value={c}>{CONDITION_LABELS[c]}</option>
          ))}
        </select>
      </div>

      <div className="bulk-group">
        <label>Price at:</label>
        <select
          onChange={(e) => onSetPricePercent(Number(e.target.value))}
          disabled={isLoading}
          defaultValue="90"
        >
          <option value="80">80% of market</option>
          <option value="85">85% of market</option>
          <option value="90">90% of market</option>
          <option value="95">95% of market</option>
          <option value="100">100% of market</option>
        </select>
      </div>

      <button onClick={onMergeDuplicates} disabled={isLoading}>
        Merge Duplicates
      </button>
    </div>
  );
}

// Individual Card Item
function CardItem({ card, sessionId }: { card: Card; sessionId: string }) {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);

  const updateMutation = useMutation({
    mutationFn: (updates: { condition?: Condition; quantity?: number; price_cents?: number }) =>
      api.updateCard(sessionId, card.id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
    },
  });

  const statusClass = card.status;
  const imageUrl = api.getCardImageUrl(sessionId, card.id);

  return (
    <div className={`card-item ${statusClass}`} onClick={() => setExpanded(!expanded)}>
      <div className="card-image">
        <img src={imageUrl} alt={card.filename} loading="lazy" />
      </div>

      <div className="card-info">
        {card.identification ? (
          <>
            <div className="card-name">{card.identification.name}</div>
            <div className="card-set">
              {card.identification.set_name} #{card.identification.number}
            </div>
            <div className="card-variant">
              {VARIANT_LABELS[card.identification.variant]}
              <span className={`confidence ${card.identification.confidence}`}>
                {card.identification.confidence}
              </span>
            </div>
          </>
        ) : (
          <div className="card-name">Unknown Card</div>
        )}

        {card.catalog_entry && (
          <div className="card-price">
            Market: ${card.catalog_entry.market_price?.toFixed(2) ?? "N/A"}
          </div>
        )}

        {card.error && <div className="card-error">{card.error}</div>}
      </div>

      {expanded && (
        <div className="card-details" onClick={(e) => e.stopPropagation()}>
          <div className="detail-row">
            <label>Condition:</label>
            <select
              value={card.condition}
              onChange={(e) => updateMutation.mutate({ condition: e.target.value as Condition })}
            >
              {(Object.keys(CONDITION_LABELS) as Condition[]).map((c) => (
                <option key={c} value={c}>{CONDITION_LABELS[c]}</option>
              ))}
            </select>
          </div>

          <div className="detail-row">
            <label>Quantity:</label>
            <input
              type="number"
              min="1"
              value={card.quantity}
              onChange={(e) => updateMutation.mutate({ quantity: Number(e.target.value) })}
            />
          </div>

          <div className="detail-row">
            <label>Price:</label>
            <input
              type="number"
              step="0.01"
              value={card.price_cents ? (card.price_cents / 100).toFixed(2) : ""}
              onChange={(e) => updateMutation.mutate({ price_cents: Math.round(Number(e.target.value) * 100) })}
            />
          </div>

          {card.grading_assessment && (
            <div className="grading-info">
              <h4>Grading Assessment</h4>
              <div className={`grade-likelihood ${card.grading_assessment.likelihood}`}>
                PSA 9+ Likelihood: {card.grading_assessment.likelihood}
              </div>
              {card.grading_assessment.centering_score && (
                <div>Centering: {card.grading_assessment.centering_score}</div>
              )}
              {card.grading_assessment.corners && (
                <div>Corners: {card.grading_assessment.corners}</div>
              )}
              {card.grading_assessment.edges && (
                <div>Edges: {card.grading_assessment.edges}</div>
              )}
              {card.grading_assessment.surface && (
                <div>Surface: {card.grading_assessment.surface}</div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default App;
