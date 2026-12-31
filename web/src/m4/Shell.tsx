import { Suspense, lazy, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BatchesView } from "./Batches";
import { CalibrationView } from "./Calibration";
import { CalscanView } from "./Calscan";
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

type Route = "dashboard" | "batches" | "review" | "drafts" | "inventory" | "grading" | "calibration" | "calscan" | "settings" | "legacy";
const ROUTES: { id: Route; label: string; key: string }[] = [
  { id: "dashboard", label: "Dashboard", key: "g d" },
  { id: "batches", label: "Batches", key: "g b" },
  { id: "review", label: "Review", key: "g r" },
  { id: "drafts", label: "Drafts", key: "g a" },
  { id: "inventory", label: "Inventory", key: "g i" },
  { id: "grading", label: "Grading", key: "g g" },
  { id: "calibration", label: "Calibration", key: "g c" },
  { id: "calscan", label: "Calibration scans", key: "g p" },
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
              <button key={r.id} className={route === r.id ? "on" : ""} onClick={() => nav(r.id)}>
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
