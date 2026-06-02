import React, { useState, useCallback, useEffect } from "react";
import { QueryClient, QueryClientProvider, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";
import type { Card, Condition } from "./types";
import { CONDITION_LABELS, VARIANT_LABELS } from "./types";
import { EbayPublishPanel } from "./components/EbayPublishPanel";
import { SettingsView } from "./components/SettingsView";
import "./App.css";

const queryClient = new QueryClient();

type AppView = "queue" | "collection" | "settings";

function App() {
  const [appView, setAppView] = useState<AppView>("queue");

  return (
    <QueryClientProvider client={queryClient}>
      <div className="app">
        <header>
          <h1>Pokemon Card Scanner</h1>
          <nav className="app-nav">
            <button
              className={appView === "queue" ? "active" : ""}
              onClick={() => setAppView("queue")}
            >
              Scan Queue
            </button>
            <button
              className={appView === "collection" ? "active" : ""}
              onClick={() => setAppView("collection")}
            >
              Collection
            </button>
            <button
              className={appView === "settings" ? "active" : ""}
              onClick={() => setAppView("settings")}
            >
              Settings
            </button>
          </nav>
        </header>
        <main>
          {appView === "queue" && <ScanQueue />}
          {appView === "collection" && <Collection />}
          {appView === "settings" && <SettingsView />}
        </main>
      </div>
    </QueryClientProvider>
  );
}

// ============================================================================
// SCAN QUEUE VIEW
// ============================================================================

type QueueView = "browse" | "processing" | "review";

function ScanQueue() {
  const [view, setView] = useState<QueueView>("browse");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [selectedImages, setSelectedImages] = useState<Set<string>>(new Set());
  const [imageRotations, setImageRotations] = useState<Map<string, number>>(new Map());
  const [processingStatus, setProcessingStatus] = useState({ current: 0, total: 0, currentCard: "" });
  const [newImageCount, setNewImageCount] = useState(0);

  const queryClient = useQueryClient();

  const { data: session, refetch: refetchSession } = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => (sessionId ? api.getSession(sessionId) : null),
    enabled: !!sessionId,
  });

  // Subscribe to queue events for real-time new file notifications
  useEffect(() => {
    const unsubscribe = api.subscribeToQueue((event) => {
      if (event.type === "init") {
        const data = event.data as { queued_count: number };
        setNewImageCount(data.queued_count);
      } else if (event.type === "new_image") {
        // New image detected - refresh the image list
        setNewImageCount((prev) => prev + 1);
        queryClient.invalidateQueries({ queryKey: ["images"] });
        queryClient.invalidateQueries({ queryKey: ["image-dates"] });
        queryClient.invalidateQueries({ queryKey: ["queue"] });
      }
    });

    return () => unsubscribe();
  }, [queryClient]);

  const createSessionFromQueueMutation = useMutation({
    mutationFn: (images: api.ImageWithRotation[]) => api.createSessionFromQueue(images),
    onSuccess: (data) => {
      setSessionId(data.session_id);
      setProcessingStatus({ current: 0, total: data.total, currentCard: "" });
      setView("processing");
      startProcessing(data.session_id);
      // Clear selection, rotations, and refresh queue
      setSelectedImages(new Set());
      setImageRotations(new Map());
      queryClient.invalidateQueries({ queryKey: ["queue"] });
    },
  });

  const startProcessing = useCallback((sid: string) => {
    api.subscribeToProcessing(sid, (event) => {
      if (event.type === "processing") {
        const data = event.data as { card_id: string; filename: string };
        setProcessingStatus((prev) => ({ ...prev, currentCard: data.filename }));
      } else if (event.type === "complete") {
        setProcessingStatus((prev) => ({ ...prev, current: prev.current + 1 }));
        queryClient.invalidateQueries({ queryKey: ["session", sid] });
      } else if (event.type === "done") {
        setView("review");
        refetchSession();
        // Refresh the image dates to show updated processed status
        queryClient.invalidateQueries({ queryKey: ["image-dates"] });
        queryClient.invalidateQueries({ queryKey: ["images"] });
        queryClient.invalidateQueries({ queryKey: ["queue"] });
      }
    });
  }, [queryClient, refetchSession]);

  const handleProcessSelected = () => {
    // Create session from selected images with rotation info
    const images = Array.from(selectedImages).map(path => ({
      path,
      rotation_angle: imageRotations.get(path) || 0,
    }));
    createSessionFromQueueMutation.mutate(images);
  };

  const handleBackToBrowse = () => {
    setView("browse");
    setSessionId(null);
    setSelectedImages(new Set());
  };

  return (
    <div className="scan-queue">
      {view === "browse" && (
        <ImageBrowser
          selectedImages={selectedImages}
          onSelectionChange={setSelectedImages}
          imageRotations={imageRotations}
          onRotationChange={setImageRotations}
          onProcess={handleProcessSelected}
          isProcessing={createSessionFromQueueMutation.isPending}
          newImageCount={newImageCount}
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
          onBack={handleBackToBrowse}
        />
      )}
    </div>
  );
}

// Image Browser - Browse NAS folder images
function ImageBrowser({
  selectedImages,
  onSelectionChange,
  imageRotations,
  onRotationChange,
  onProcess,
  isProcessing,
  newImageCount: _newImageCount = 0,
}: {
  selectedImages: Set<string>;
  onSelectionChange: (selected: Set<string>) => void;
  imageRotations: Map<string, number>;
  onRotationChange: (rotations: Map<string, number>) => void;
  onProcess: () => void;
  isProcessing: boolean;
  newImageCount?: number;
}) {
  const [filterDate, setFilterDate] = useState<string | null>(null);
  const [showProcessed, setShowProcessed] = useState(true);
  const [showNew, setShowNew] = useState(true);
  const [deleteMode, setDeleteMode] = useState(false);
  const [selectedForDelete, setSelectedForDelete] = useState<Set<string>>(new Set());

  const queryClient = useQueryClient();

  const { data: datesData, isLoading: datesLoading } = useQuery({
    queryKey: ["image-dates"],
    queryFn: api.listDates,
  });

  const { data: imagesData, isLoading: imagesLoading } = useQuery({
    queryKey: ["images", filterDate, showProcessed, showNew],
    queryFn: () => api.listImages({
      date: filterDate || undefined,
      show_processed: showProcessed,
      show_new: showNew,
    }),
  });

  const handleRefresh = () => {
    window.location.reload();
  };

  const { data: imageConfig } = useQuery({
    queryKey: ["image-config"],
    queryFn: api.getImageConfig,
  });

  const toggleImageMutation = useMutation({
    mutationFn: (config: { rotate?: boolean }) => api.updateImageConfig(config),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["image-config"] });
    },
  });

  const deleteImagesMutation = useMutation({
    mutationFn: (filenames: string[]) => api.deleteMultipleImages(filenames),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["images"] });
      queryClient.invalidateQueries({ queryKey: ["image-dates"] });
      setSelectedForDelete(new Set());
      setDeleteMode(false);
    },
  });

  const handleToggleDeleteSelect = (filename: string) => {
    const newSelected = new Set(selectedForDelete);
    if (newSelected.has(filename)) {
      newSelected.delete(filename);
    } else {
      newSelected.add(filename);
    }
    setSelectedForDelete(newSelected);
  };

  const handleSelectAllForDelete = () => {
    if (!imagesData) return;
    const allFilenames = imagesData.groups.flatMap(g => g.images.map(img => img.filename));
    const allSelected = allFilenames.every(f => selectedForDelete.has(f));

    if (allSelected) {
      setSelectedForDelete(new Set());
    } else {
      setSelectedForDelete(new Set(allFilenames));
    }
  };

  const handleDeleteSelected = () => {
    if (selectedForDelete.size === 0) return;
    if (confirm(`Delete ${selectedForDelete.size} images? This cannot be undone.`)) {
      deleteImagesMutation.mutate(Array.from(selectedForDelete));
    }
  };

  const handleCancelDelete = () => {
    setDeleteMode(false);
    setSelectedForDelete(new Set());
  };

  const handleSelectAll = (date: string) => {
    const group = imagesData?.groups.find(g => g.date === date);
    if (!group) return;

    const newSelected = new Set(selectedImages);
    const allSelected = group.images.every(img => selectedImages.has(img.path));

    if (allSelected) {
      // Deselect all in this group
      group.images.forEach(img => newSelected.delete(img.path));
    } else {
      // Select all unprocessed in this group
      group.images.forEach(img => {
        if (!img.processed) newSelected.add(img.path);
      });
    }
    onSelectionChange(newSelected);
  };

  const handleToggleImage = (path: string) => {
    const newSelected = new Set(selectedImages);
    if (newSelected.has(path)) {
      newSelected.delete(path);
    } else {
      newSelected.add(path);
    }
    onSelectionChange(newSelected);
  };

  const handleSelectAllNew = () => {
    if (!imagesData) return;
    const newSelected = new Set<string>();
    imagesData.groups.forEach(group => {
      group.images.forEach(img => {
        if (!img.processed) newSelected.add(img.path);
      });
    });
    onSelectionChange(newSelected);
  };

  if (datesLoading) {
    return <div className="loading">Loading scan dates...</div>;
  }

  if (!imageConfig?.nas_accessible) {
    return (
      <div className="nas-error">
        <h2>NAS Not Connected</h2>
        <p>Cannot access scan folder at {imageConfig?.nas_path}</p>
        <p>Check that the NAS is mounted and accessible.</p>
      </div>
    );
  }

  return (
    <div className="image-browser">
      <div className="browser-header">
        <h2>Scan Queue</h2>
        <div className="browser-stats">
          <span className="stat new">{datesData?.total_new || 0} new</span>
          <span className="stat processed">{datesData?.total_processed || 0} processed</span>
        </div>
      </div>

      <div className="browser-toolbar">
        <button onClick={handleRefresh} className="refresh-button" title="Refresh">
          ↻
        </button>
        <div className="filter-group">
          <label>Date:</label>
          <select
            value={filterDate || ""}
            onChange={(e) => setFilterDate(e.target.value || null)}
          >
            <option value="">All dates</option>
            {datesData?.dates.map(d => (
              <option key={d.date} value={d.date}>
                {d.date} ({d.new} new, {d.processed} processed)
              </option>
            ))}
          </select>
        </div>

        <div className="filter-group">
          <label>
            <input
              type="checkbox"
              checked={showNew}
              onChange={(e) => setShowNew(e.target.checked)}
            />
            Show new
          </label>
          <label>
            <input
              type="checkbox"
              checked={showProcessed}
              onChange={(e) => setShowProcessed(e.target.checked)}
            />
            Show processed
          </label>
        </div>

        <div className="filter-group">
          <label>
            <input
              type="checkbox"
              checked={imageConfig?.rotate_images || false}
              onChange={(e) => toggleImageMutation.mutate({ rotate: e.target.checked })}
            />
            Rotate 180°
          </label>
        </div>

        {deleteMode ? (
          <div className="select-mode-actions">
            <span className="selected-count">{selectedForDelete.size} selected</span>
            <button onClick={handleSelectAllForDelete} className="secondary">
              {imagesData?.groups.flatMap(g => g.images).every(img => selectedForDelete.has(img.filename)) ? "Deselect All" : "Select All"}
            </button>
            <button
              onClick={handleDeleteSelected}
              className="delete-button"
              disabled={selectedForDelete.size === 0 || deleteImagesMutation.isPending}
            >
              {deleteImagesMutation.isPending ? "Deleting..." : `Delete ${selectedForDelete.size}`}
            </button>
            <button onClick={handleCancelDelete} className="secondary">
              Cancel
            </button>
          </div>
        ) : (
          <div className="selection-actions">
            <button onClick={() => setDeleteMode(true)} className="secondary delete-mode-btn">
              Delete
            </button>
            <button onClick={handleSelectAllNew} className="secondary">
              Select All New
            </button>
            <button
              onClick={onProcess}
              disabled={selectedImages.size === 0 || isProcessing}
              className="primary"
            >
              {isProcessing ? "Processing..." : `Process ${selectedImages.size} Selected`}
            </button>
          </div>
        )}
      </div>

      {imagesLoading ? (
        <div className="loading">Loading images...</div>
      ) : imagesData?.groups.length === 0 ? (
        <div className="empty-state">
          <h3>No Images Found</h3>
          <p>Scan some cards with VueScan to get started.</p>
        </div>
      ) : (
        <div className="image-groups">
          {imagesData?.groups.map(group => (
            <div key={group.date} className="date-group">
              <div className="date-header">
                <h3>{group.date}</h3>
                <span className="date-stats">
                  {group.count - group.processed_count} new / {group.count} total
                </span>
                <button
                  onClick={() => handleSelectAll(group.date)}
                  className="select-all-button"
                >
                  {group.images.filter(img => !img.processed).every(img => selectedImages.has(img.path))
                    ? "Deselect All"
                    : "Select New"}
                </button>
              </div>

              <div className="image-grid">
                {group.images.map(img => {
                  const rotation = imageRotations.get(img.path) || 0;
                  const handleRotate = (angle: number, e: React.MouseEvent) => {
                    e.stopPropagation();
                    const newRotations = new Map(imageRotations);
                    const newAngle = (rotation + angle + 360) % 360;
                    if (newAngle === 0) {
                      newRotations.delete(img.path);
                    } else {
                      newRotations.set(img.path, newAngle);
                    }
                    onRotationChange(newRotations);
                  };
                  return (
                  <div
                    key={img.path}
                    className={`image-item ${img.processed ? "processed" : "new"} ${selectedImages.has(img.path) ? "selected" : ""} ${deleteMode ? "delete-mode" : ""} ${selectedForDelete.has(img.filename) ? "selected-delete" : ""}`}
                    onClick={() => {
                      if (deleteMode) {
                        handleToggleDeleteSelect(img.filename);
                      } else if (!img.processed) {
                        handleToggleImage(img.path);
                      }
                    }}
                  >
                    {deleteMode && (
                      <div className="delete-checkbox">
                        <input
                          type="checkbox"
                          checked={selectedForDelete.has(img.filename)}
                          onChange={() => handleToggleDeleteSelect(img.filename)}
                          onClick={(e) => e.stopPropagation()}
                        />
                      </div>
                    )}
                    <img
                      src={api.getThumbnailUrl(img.filename, 200)}
                      alt={img.filename}
                      loading="lazy"
                      style={{ transform: `rotate(${rotation}deg)` }}
                    />
                    {img.processed && !deleteMode && (
                      <div className="processed-badge">Processed</div>
                    )}
                    {selectedImages.has(img.path) && !deleteMode && (
                      <div className="selected-badge">✓</div>
                    )}
                    {!img.processed && !deleteMode && (
                      <div className="rotate-buttons" onClick={(e) => e.stopPropagation()}>
                        <button
                          className="rotate-btn"
                          onClick={(e) => handleRotate(-90, e)}
                          title="Rotate 90° counter-clockwise"
                        >
                          ↺
                        </button>
                        <button
                          className="rotate-btn"
                          onClick={(e) => handleRotate(90, e)}
                          title="Rotate 90° clockwise"
                        >
                          ↻
                        </button>
                      </div>
                    )}
                    {rotation !== 0 && (
                      <div className="rotation-badge">{rotation}°</div>
                    )}
                    <div className="image-filename">{img.filename}</div>
                  </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// Processing View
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

// Review View - After processing a batch
function ReviewView({
  session,
  onBack,
}: {
  session: api.SessionSummary & { cards: Card[] };
  onBack: () => void;
}) {
  const queryClient = useQueryClient();

  const bulkUpdateMutation = useMutation({
    mutationFn: (updates: { condition?: Condition; price_percent?: number }) =>
      api.bulkUpdate(session.id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", session.id] });
    },
  });

  const confirmAllMutation = useMutation({
    mutationFn: () => api.confirmAllCards(session.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", session.id] });
      queryClient.invalidateQueries({ queryKey: ["image-dates"] });
      queryClient.invalidateQueries({ queryKey: ["images"] });
    },
  });

  const matchedCards = session.cards.filter((c) => c.status === "matched");
  const reviewCards = session.cards.filter((c) => c.status === "review");
  const errorCards = session.cards.filter((c) => c.status === "error");
  const confirmedCards = session.cards.filter((c) => c.confirmed);
  const unconfirmedCards = session.cards.filter((c) => !c.confirmed);

  return (
    <div className="review-view">
      <div className="review-header">
        <button onClick={onBack} className="back-button">
          ← Back to Queue
        </button>
        <h2>Review Batch</h2>
        <div className="stats">
          <span className="stat confirmed">{confirmedCards.length} confirmed</span>
          <span className="stat unconfirmed">{unconfirmedCards.length} pending</span>
          <span className="stat review">{reviewCards.length} needs review</span>
          <span className="stat error">{errorCards.length} errors</span>
        </div>
      </div>

      <div className="confirm-bar">
        <p className="confirm-hint">
          Review each card and click ✓ to confirm or ✕ to reject. Only confirmed cards are marked as processed.
        </p>
        <button
          className="confirm-all-btn"
          onClick={() => confirmAllMutation.mutate()}
          disabled={confirmAllMutation.isPending || unconfirmedCards.length === 0}
        >
          {confirmAllMutation.isPending ? "Confirming..." : `Confirm All (${unconfirmedCards.length})`}
        </button>
      </div>

      <div className="bulk-bar">
        <div className="bulk-group">
          <label>Set All Condition:</label>
          <select
            onChange={(e) => bulkUpdateMutation.mutate({ condition: e.target.value as Condition })}
            disabled={bulkUpdateMutation.isPending}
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
            onChange={(e) => bulkUpdateMutation.mutate({ price_percent: Number(e.target.value) })}
            disabled={bulkUpdateMutation.isPending}
            defaultValue="90"
          >
            <option value="80">80% of market</option>
            <option value="85">85% of market</option>
            <option value="90">90% of market</option>
            <option value="95">95% of market</option>
            <option value="100">100% of market</option>
          </select>
        </div>
      </div>

      <div className="card-grid">
        {session.cards.map((card) => (
          <CardItem key={card.id} card={card} sessionId={session.id} />
        ))}
      </div>

      <EbayPublishPanel
        session={session}
        onPublishComplete={() => {
          queryClient.invalidateQueries({ queryKey: ["session", session.id] });
        }}
      />

      <div className="export-bar">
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

// ============================================================================
// COLLECTION VIEW
// ============================================================================

function Collection() {
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [selectedCards, setSelectedCards] = useState<Set<string>>(new Set());
  const [selectMode, setSelectMode] = useState(false);
  const limit = 50;

  const queryClient = useQueryClient();

  const { data: stats } = useQuery({
    queryKey: ["collection-stats"],
    queryFn: api.getCollectionStats,
  });

  const { data: cardsData, isLoading } = useQuery({
    queryKey: ["collection-cards", statusFilter, page],
    queryFn: () => api.listCollectionCards({
      status: statusFilter || undefined,
      limit,
      offset: page * limit,
    }),
  });

  const bulkDeleteMutation = useMutation({
    mutationFn: async (cardIds: string[]) => {
      // Delete cards sequentially
      for (const id of cardIds) {
        await api.deleteCollectionCard(id);
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collection-cards"] });
      queryClient.invalidateQueries({ queryKey: ["collection-stats"] });
      setSelectedCards(new Set());
      setSelectMode(false);
    },
  });

  const handleToggleCard = (cardId: string) => {
    const newSelected = new Set(selectedCards);
    if (newSelected.has(cardId)) {
      newSelected.delete(cardId);
    } else {
      newSelected.add(cardId);
    }
    setSelectedCards(newSelected);
  };

  const handleSelectAll = () => {
    if (!cardsData) return;
    const allIds = cardsData.cards.map(c => c.id);
    const allSelected = allIds.every(id => selectedCards.has(id));

    if (allSelected) {
      setSelectedCards(new Set());
    } else {
      setSelectedCards(new Set(allIds));
    }
  };

  const handleDeleteSelected = () => {
    if (selectedCards.size === 0) return;
    if (confirm(`Delete ${selectedCards.size} selected cards? This cannot be undone.`)) {
      bulkDeleteMutation.mutate(Array.from(selectedCards));
    }
  };

  const handleCancelSelect = () => {
    setSelectMode(false);
    setSelectedCards(new Set());
  };

  const totalValue = stats ? (stats.total_value_cents / 100).toFixed(2) : "0.00";

  return (
    <div className="collection">
      <div className="collection-header">
        <h2>Collection</h2>
        <div className="collection-stats">
          <span className="stat total">{stats?.total || 0} cards</span>
          <span className="stat matched">{stats?.matched || 0} matched</span>
          <span className="stat review">{stats?.review || 0} review</span>
          <span className="stat value">${totalValue} value</span>
        </div>
      </div>

      <div className="collection-toolbar">
        <div className="filter-group">
          <label>Status:</label>
          <select
            value={statusFilter || ""}
            onChange={(e) => {
              setStatusFilter(e.target.value || null);
              setPage(0);
            }}
          >
            <option value="">All</option>
            <option value="matched">Matched</option>
            <option value="review">Needs Review</option>
            <option value="error">Errors</option>
          </select>
        </div>

        {selectMode ? (
          <div className="select-mode-actions">
            <span className="selected-count">{selectedCards.size} selected</span>
            <button onClick={handleSelectAll} className="secondary">
              {cardsData?.cards.every(c => selectedCards.has(c.id)) ? "Deselect All" : "Select All"}
            </button>
            <button
              onClick={handleDeleteSelected}
              className="delete-button"
              disabled={selectedCards.size === 0 || bulkDeleteMutation.isPending}
            >
              {bulkDeleteMutation.isPending ? "Deleting..." : `Delete ${selectedCards.size}`}
            </button>
            <button onClick={handleCancelSelect} className="secondary">
              Cancel
            </button>
          </div>
        ) : (
          <div className="toolbar-actions">
            <button onClick={() => setSelectMode(true)} className="secondary">
              Select
            </button>
            <a
              href={api.getCollectionExportUrl(statusFilter || "matched")}
              download="tcgplayer-collection.csv"
              className="button primary"
            >
              Export {statusFilter || "Matched"} Cards
            </a>
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="loading">Loading cards...</div>
      ) : cardsData?.cards.length === 0 ? (
        <div className="empty-state">
          <h3>No Cards Found</h3>
          <p>Process some scans to build your collection.</p>
        </div>
      ) : (
        <>
          <div className="card-grid">
            {cardsData?.cards.map((card) => (
              <CollectionCardItem
                key={card.id}
                card={card}
                selectMode={selectMode}
                isSelected={selectedCards.has(card.id)}
                onToggleSelect={() => handleToggleCard(card.id)}
              />
            ))}
          </div>

          {cardsData && cardsData.total > limit && (
            <div className="pagination">
              <button
                onClick={() => setPage(p => Math.max(0, p - 1))}
                disabled={page === 0}
              >
                Previous
              </button>
              <span>
                Page {page + 1} of {Math.ceil(cardsData.total / limit)}
              </span>
              <button
                onClick={() => setPage(p => p + 1)}
                disabled={(page + 1) * limit >= cardsData.total}
              >
                Next
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

// Collection Card Item - Similar to CardItem but uses collection API
function CollectionCardItem({
  card,
  selectMode = false,
  isSelected = false,
  onToggleSelect,
}: {
  card: Card;
  selectMode?: boolean;
  isSelected?: boolean;
  onToggleSelect?: () => void;
}) {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [showSearch, setShowSearch] = useState(false);

  const updateMutation = useMutation({
    mutationFn: (updates: { condition?: Condition; quantity?: number; price_cents?: number; product_id?: number }) =>
      api.updateCollectionCard(card.id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collection-cards"] });
      queryClient.invalidateQueries({ queryKey: ["collection-stats"] });
      setShowSearch(false);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteCollectionCard(card.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collection-cards"] });
      queryClient.invalidateQueries({ queryKey: ["collection-stats"] });
    },
  });

  const statusClass = card.status;
  // Use the collection card image endpoint
  const imageUrl = api.getCollectionCardImageUrl(card.id);
  const needsReview = card.status === "review" || card.status === "error";

  const handleDelete = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (confirm("Delete this card from your collection?")) {
      deleteMutation.mutate();
    }
  };

  const handleClick = () => {
    if (selectMode && onToggleSelect) {
      onToggleSelect();
    } else {
      setExpanded(!expanded);
    }
  };

  return (
    <>
      <div
        className={`card-item ${statusClass} ${selectMode ? 'select-mode' : ''} ${isSelected ? 'selected' : ''}`}
        onClick={handleClick}
      >
        {selectMode && (
          <div className="select-checkbox">
            <input
              type="checkbox"
              checked={isSelected}
              onChange={onToggleSelect}
              onClick={(e) => e.stopPropagation()}
            />
          </div>
        )}
        <div className="card-image">
          <img src={imageUrl} alt={card.filename} loading="lazy" />
          {needsReview && (
            <button
              className="search-button"
              onClick={(e) => {
                e.stopPropagation();
                setShowSearch(true);
              }}
            >
              Search
            </button>
          )}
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
                {card.identification.language && card.identification.language !== "English" && (
                  <span className="language-tag">{card.identification.language}</span>
                )}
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

            {card.centering && (
              <div className="centering-info">
                <h4>Centering</h4>
                <div className="centering-values">
                  <div className="centering-axis">
                    <span className="axis-label">L/R</span>
                    <span className={`axis-value ${Math.abs(50 - card.centering.left_pct) <= 5 ? 'good' : Math.abs(50 - card.centering.left_pct) <= 10 ? 'ok' : 'poor'}`}>
                      {card.centering.left_right}
                    </span>
                  </div>
                  <div className="centering-axis">
                    <span className="axis-label">T/B</span>
                    <span className={`axis-value ${Math.abs(50 - card.centering.top_pct) <= 5 ? 'good' : Math.abs(50 - card.centering.top_pct) <= 10 ? 'ok' : 'poor'}`}>
                      {card.centering.top_bottom}
                    </span>
                  </div>
                </div>
                <div className={`grade-estimate ${card.centering.grade_estimate.includes('10') ? 'excellent' : card.centering.grade_estimate.includes('9') ? 'good' : 'fair'}`}>
                  {card.centering.grade_estimate}
                </div>
              </div>
            )}

            <div className="card-actions">
              <button
                className="search-manual-button"
                onClick={() => setShowSearch(true)}
              >
                Manual Search
              </button>
              <button
                className="delete-button"
                onClick={handleDelete}
                disabled={deleteMutation.isPending}
              >
                Delete
              </button>
            </div>
          </div>
        )}
      </div>

      {showSearch && (
        <CardSearchModal
          card={card}
          imageUrl={imageUrl}
          onSelect={(productId) => updateMutation.mutate({ product_id: productId })}
          onClose={() => setShowSearch(false)}
          isLoading={updateMutation.isPending}
        />
      )}
    </>
  );
}

// Card Item for Review View (uses session API)
function CardItem({ card, sessionId }: { card: Card; sessionId: string }) {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [showSearch, setShowSearch] = useState(false);

  const updateMutation = useMutation({
    mutationFn: (updates: { condition?: Condition; quantity?: number; price_cents?: number; product_id?: number }) =>
      api.updateCard(sessionId, card.id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
      setShowSearch(false);
    },
  });

  const confirmMutation = useMutation({
    mutationFn: () => api.confirmCard(sessionId, card.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
      queryClient.invalidateQueries({ queryKey: ["image-dates"] });
      queryClient.invalidateQueries({ queryKey: ["images"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteCard(sessionId, card.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
      queryClient.invalidateQueries({ queryKey: ["image-dates"] });
      queryClient.invalidateQueries({ queryKey: ["images"] });
    },
  });

  const reprocessMutation = useMutation({
    mutationFn: (rotationAngle: number) => api.reprocessCard(sessionId, card.id, rotationAngle),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["session", sessionId] });
    },
  });

  const statusClass = card.status;
  const imageUrl = api.getCardImageUrl(sessionId, card.id);
  const needsReview = card.status === "review" || card.status === "error";
  const isReprocessing = reprocessMutation.isPending;

  const handleConfirm = (e: React.MouseEvent) => {
    e.stopPropagation();
    confirmMutation.mutate();
  };

  const handleReject = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (confirm("Reject this card? It will be removed and the image can be re-processed.")) {
      deleteMutation.mutate();
    }
  };

  return (
    <>
      <div className={`card-item ${statusClass} ${card.confirmed ? 'confirmed' : 'unconfirmed'}`} onClick={() => setExpanded(!expanded)}>
        {/* Confirm/Reject buttons */}
        {!card.confirmed && (
          <div className="card-actions-overlay" onClick={(e) => e.stopPropagation()}>
            <button
              className="confirm-btn"
              onClick={handleConfirm}
              disabled={confirmMutation.isPending}
              title="Confirm identification"
            >
              ✓
            </button>
            <button
              className="reject-btn"
              onClick={handleReject}
              disabled={deleteMutation.isPending}
              title="Reject and re-process"
            >
              ✕
            </button>
          </div>
        )}
        {card.confirmed && (
          <div className="confirmed-badge">✓ Confirmed</div>
        )}
        {card.ebay_status === "published" && (
          <div className="ebay-badge ebay-published">✓ Listed</div>
        )}
        {card.ebay_status === "failed" && (
          <div className="ebay-badge ebay-failed" title={card.ebay_error || "Publishing failed"}>⚠ Failed</div>
        )}

        <div className="card-image">
          <img src={imageUrl} alt={card.filename} loading="lazy" />
          {needsReview && (
            <button
              className="search-button"
              onClick={(e) => {
                e.stopPropagation();
                setShowSearch(true);
              }}
            >
              Search
            </button>
          )}
          {!card.confirmed && (
            <div className="rotate-buttons" onClick={(e) => e.stopPropagation()}>
              <button
                className="rotate-btn"
                onClick={() => reprocessMutation.mutate(270)}
                disabled={isReprocessing}
                title="Rotate 90° counter-clockwise and re-identify"
              >
                ↺
              </button>
              <button
                className="rotate-btn"
                onClick={() => reprocessMutation.mutate(180)}
                disabled={isReprocessing}
                title="Rotate 180° and re-identify"
              >
                ↻↻
              </button>
              <button
                className="rotate-btn"
                onClick={() => reprocessMutation.mutate(90)}
                disabled={isReprocessing}
                title="Rotate 90° clockwise and re-identify"
              >
                ↻
              </button>
            </div>
          )}
          {isReprocessing && <div className="reprocessing-overlay">Re-identifying...</div>}
        </div>

        <div className="card-info">
          {card.identification ? (
            <>
              <div className="card-name">{card.identification.name}</div>
              <div className="card-set">
                {card.catalog_entry ? card.catalog_entry.set_name : card.identification.set_name} #{card.identification.number}
              </div>
              <div className="card-variant">
                {VARIANT_LABELS[card.identification.variant]}
                {card.identification.language && card.identification.language !== "English" && (
                  <span className="language-tag">{card.identification.language}</span>
                )}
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

            {card.centering && (
              <div className="centering-info">
                <h4>Centering</h4>
                <div className="centering-values">
                  <div className="centering-axis">
                    <span className="axis-label">L/R</span>
                    <span className={`axis-value ${Math.abs(50 - card.centering.left_pct) <= 5 ? 'good' : Math.abs(50 - card.centering.left_pct) <= 10 ? 'ok' : 'poor'}`}>
                      {card.centering.left_right}
                    </span>
                  </div>
                  <div className="centering-axis">
                    <span className="axis-label">T/B</span>
                    <span className={`axis-value ${Math.abs(50 - card.centering.top_pct) <= 5 ? 'good' : Math.abs(50 - card.centering.top_pct) <= 10 ? 'ok' : 'poor'}`}>
                      {card.centering.top_bottom}
                    </span>
                  </div>
                </div>
                <div className={`grade-estimate ${card.centering.grade_estimate.includes('10') ? 'excellent' : card.centering.grade_estimate.includes('9') ? 'good' : 'fair'}`}>
                  {card.centering.grade_estimate}
                </div>
              </div>
            )}

            <button
              className="search-manual-button"
              onClick={() => setShowSearch(true)}
            >
              Manual Search
            </button>
          </div>
        )}
      </div>

      {showSearch && (
        <CardSearchModal
          card={card}
          imageUrl={imageUrl}
          onSelect={(productId) => updateMutation.mutate({ product_id: productId })}
          onClose={() => setShowSearch(false)}
          isLoading={updateMutation.isPending}
        />
      )}
    </>
  );
}

// Card Search Modal
function CardSearchModal({
  card,
  imageUrl,
  onSelect,
  onClose,
  isLoading,
}: {
  card: Card;
  imageUrl: string;
  onSelect: (productId: number) => void;
  onClose: () => void;
  isLoading: boolean;
}) {
  const [query, setQuery] = useState(card.identification?.name || "");
  const [searchResults, setSearchResults] = useState<api.CatalogSearchResult[]>([]);
  const [searching, setSearching] = useState(false);

  const handleSearch = async () => {
    if (!query.trim()) return;
    setSearching(true);
    try {
      const results = await api.searchCatalog(query.trim());
      setSearchResults(results);
    } catch (err) {
      console.error("Search failed:", err);
    } finally {
      setSearching(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      handleSearch();
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="search-modal" onClick={(e) => e.stopPropagation()}>
        <div className="search-modal-header">
          <h3>Search Card</h3>
          <button className="close-button" onClick={onClose}>×</button>
        </div>

        <div className="search-modal-body">
          <div className="search-modal-image">
            <img src={imageUrl} alt="Card" />
          </div>

          <div className="search-modal-content">
            <div className="search-input-row">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Search by card name..."
                autoFocus
              />
              <button onClick={handleSearch} disabled={searching || !query.trim()}>
                {searching ? "..." : "Search"}
              </button>
            </div>

            <div className="search-results">
              {searchResults.length === 0 && !searching && (
                <p className="search-hint">Enter a card name and click Search</p>
              )}

              {searchResults.map((result) => (
                <div
                  key={result.product_id}
                  className="search-result-item"
                  onClick={() => onSelect(result.product_id)}
                >
                  <div className="result-main">
                    <div className="result-name">{result.product_name}</div>
                    <div className="result-set">
                      {result.set_name} #{result.number}
                    </div>
                  </div>
                  <div className="result-price">
                    {result.market_price ? `$${result.market_price.toFixed(2)}` : "N/A"}
                  </div>
                  {isLoading && <span className="loading-indicator">...</span>}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default App;
