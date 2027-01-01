import { Suspense, lazy, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BatchesView } from "./Batches";
import { CalibrationView } from "./Calibration";
import { CalscanView } from "./Calscan";
import { CollectionView, CorrectionsView } from "./Collection";
import { DashboardView } from "./Dashboard";
import { DraftsView } from "./Drafts";
import { GradingView } from "./Grading";
import { NotificationBell } from "./Notifications";
import { CardDrawer, InventoryView } from "./Inventory";
import { ReviewWorkspace } from "./Review";
import { SettingsPanel } from "./Settings";
import "./m4.css";

const Legacy = lazy(() => import("../App"));
const qc = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } });

type Route = "dashboard" | "batches" | "review" | "drafts" | "inventory" | "grading" | "calibration" | "calscan" | "collection" | "corrections" | "settings" | "legacy";
const ROUTES: { id: Route; label: string; key: string }[] = [
  { id: "dashboard", label: "Dashboard", key: "g d" },
  { id: "batches", label: "Batches", key: "g b" },
  { id: "review", label: "Review", key: "g r" },
  { id: "drafts", label: "Drafts", key: "g a" },
  { id: "inventory", label: "Inventory", key: "g i" },
  { id: "collection", label: "Collection", key: "g o" },
  { id: "grading", label: "Grading", key: "g g" },
  { id: "calibration", label: "Calibration", key: "g c" },
  { id: "calscan", label: "Calibration scans", key: "g p" },
  { id: "corrections", label: "Corrections", key: "g l" },
  { id: "settings", label: "Settings", key: "g s" },
  { id: "legacy", label: "Scanning (legacy)", key: "" },
];

function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "").split("?")[0] as Route;
  return ROUTES.some((r) => r.id === h) ? h : "dashboard";
}

export default function Shell() {
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [drawer, setDrawer] = useState<string | null>(null);
  const [reviewKey, setReviewKey] = useState(0);
  const [batchKey, setBatchKey] = useState(0);
  useEffect(() => {
    const on = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", on);
    window.addEventListener("popstate", on);
    return () => {
      window.removeEventListener("hashchange", on);
      window.removeEventListener("popstate", on);
    };
  }, []);
  const nav = (r: Route) => {
    window.history.pushState(null, "", `#/${r}`);
    setRoute(r);
  };
  // keyboard-first navigation: "g" then the page letter (shown in each tab's tooltip). Not while
  // typing, not with modifiers, and not on the Review page, whose single-key shortcuts are configurable.
  useEffect(() => {
    let armed = 0;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) return;
      if (routeFromHash() === "review") return;
      if (armed && Date.now() - armed < 1200) {
        const hit = ROUTES.find((r) => r.key === `g ${e.key.toLowerCase()}`);
        armed = 0;
        if (hit) { e.preventDefault(); window.history.pushState(null, "", `#/${hit.id}`); setRoute(hit.id); }
        return;
      }
      if (e.key === "g") armed = Date.now();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const openQueue = (queue: string) => {
    localStorage.setItem("pcs.review.state.v1", JSON.stringify({ queue, sort: "scan_order", current: null }));
    setReviewKey((k) => k + 1);
    nav("review");
  };
  const reviewCard = (id: string) => {
    const s = JSON.parse(localStorage.getItem("pcs.review.state.v1") || "{}");
    localStorage.setItem("pcs.review.state.v1", JSON.stringify({ ...s, queue: "all", current: id }));
    setDrawer(null);
    setReviewKey((k) => k + 1);
    nav("review");
  };
  return (
    <QueryClientProvider client={qc}>
      <div className="m4">
        <header className="topbar">
          <div className="brand">Card Inventory</div>
          <nav>
            {ROUTES.map((r) => (
              <button key={r.id} className={route === r.id ? "on" : ""} onClick={() => nav(r.id)} title={r.key ? `keys: ${r.key}` : undefined}>
                {r.label}
              </button>
            ))}
          </nav>
          <span className="spacer" />
          <NotificationBell onBatch={(id) => { localStorage.setItem("pcs.batch.sel", id); setBatchKey((k) => k + 1); nav("batches"); }} />
          <span className="dim small">local · eBay sandbox only · cloud AI off</span>
        </header>
        <main className={`main main-${route}`}>
          {route === "dashboard" && <DashboardView onQueue={openQueue} />}
          {route === "batches" && <BatchesView key={batchKey} onOpenCard={setDrawer} onReview={reviewCard} />}
          {route === "review" && <ReviewWorkspace key={reviewKey} onOpenCard={setDrawer} />}
          {route === "drafts" && <DraftsView onOpenCard={setDrawer} />}
          {route === "inventory" && <InventoryView onOpenCard={setDrawer} />}
          {route === "grading" && <GradingView onOpenCard={setDrawer} />}
          {route === "calibration" && <CalibrationView />}
          {route === "calscan" && <CalscanView />}
          {route === "collection" && <CollectionView onOpenCard={setDrawer} />}
          {route === "corrections" && <CorrectionsView onOpenCard={setDrawer} />}
          {route === "settings" && <SettingsPanel />}
          {route === "legacy" && (
            <Suspense fallback={<div className="empty big">Loading…</div>}>
              <div className="legacy">
                <Legacy />
              </div>
            </Suspense>
          )}
        </main>
        {drawer && <CardDrawer id={drawer} onClose={() => setDrawer(null)} onReview={reviewCard} />}
      </div>
    </QueryClientProvider>
  );
}
