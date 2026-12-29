import { useRef, useState } from "react";
import { regionStyle } from "./regions";
import type { Box, View } from "./regions";
import type { MouseEvent as RMouseEvent, WheelEvent as RWheelEvent } from "react";

export function Loupe({ src, box, cardBox, label, onClick, active }: {
  src: string;
  box: Box;
  cardBox?: Box;
  label: string;
  onClick?: () => void;
  active?: boolean;
}) {
  return (
    <button className={`loupe ${active ? "on" : ""}`} onClick={onClick} title={`Zoom to ${label}`} type="button">
      <div className="loupe-img" style={regionStyle(src, box, cardBox)} />
      <span>{label}</span>
    </button>
  );
}

export function Viewer({ src, alt, view, setView, badge }: {
  src: string;
  alt: string;
  view: View;
  setView: (f: (v: View) => View) => void;
  badge?: string;
}) {
  const drag = useRef<{ x: number; y: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState<string | null>(null);

  const onWheel = (e: RWheelEvent) => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return;
    const mx = ((e.clientX - r.left) / r.width - 0.5) * 100;
    const my = ((e.clientY - r.top) / r.height - 0.5) * 100;
    setView((v) => {
      const s = Math.max(1, Math.min(8, v.scale * (e.deltaY < 0 ? 1.18 : 1 / 1.18)));
      if (s === 1) return { scale: 1, x: 0, y: 0 };
      const k = s / v.scale;
      return { scale: s, x: mx - (mx - v.x) * k, y: my - (my - v.y) * k };
    });
  };
  const onDown = (e: RMouseEvent) => {
    drag.current = { x: e.clientX, y: e.clientY };
  };
  const onMove = (e: RMouseEvent) => {
    if (!drag.current || !box.current) return;
    const r = box.current.getBoundingClientRect();
    const dx = ((e.clientX - drag.current.x) / r.width) * 100;
    const dy = ((e.clientY - drag.current.y) / r.height) * 100;
    drag.current = { x: e.clientX, y: e.clientY };
    setView((v) => (v.scale > 1 ? { ...v, x: v.x + dx, y: v.y + dy } : v));
  };
  const end = () => {
    drag.current = null;
  };

  return (
    <div
      className={`viewer ${view.scale > 1 ? "zoomed" : ""}`}
      ref={box}
      onWheel={onWheel}
      onMouseDown={onDown}
      onMouseMove={onMove}
      onMouseUp={end}
      onMouseLeave={end}
      onDoubleClick={() => setView((v) => (v.scale > 1 ? { scale: 1, x: 0, y: 0 } : { scale: 2.5, x: 0, y: 0 }))}
    >
      {failed === src ? (
        <div className="viewer-empty">No image ({alt})</div>
      ) : (
        <img
          src={src}
          alt={alt}
          draggable={false}
          onError={() => setFailed(src)}
          style={{ transform: `translate(${view.x}%, ${view.y}%) scale(${view.scale})` }}
        />
      )}
      {badge && <div className="viewer-badge">{badge}</div>}
      {view.scale > 1 && <div className="viewer-zoom">{view.scale.toFixed(1)}×</div>}
    </div>
  );
}
