import { useCallback, useState } from "react";

// Regions as fractions of the cropped card (x0, y0, x1, y1). Card aspect 63:88.
export const REGIONS: { id: string; label: string; box: [number, number, number, number] }[] = [
  { id: "num_l", label: "Number (left)", box: [0.0, 0.9, 0.42, 1.0] },
  { id: "num_r", label: "Number (right)", box: [0.58, 0.9, 1.0, 1.0] },
  { id: "symbol", label: "Set symbol", box: [0.74, 0.5, 0.98, 0.6] },
  { id: "stamp", label: "Stamp area", box: [0.5, 0.33, 0.97, 0.56] },
  { id: "c_tl", label: "Corner TL", box: [0.0, 0.0, 0.14, 0.1] },
  { id: "c_tr", label: "Corner TR", box: [0.86, 0.0, 1.0, 0.1] },
  { id: "c_bl", label: "Corner BL", box: [0.0, 0.9, 0.14, 1.0] },
  { id: "c_br", label: "Corner BR", box: [0.86, 0.9, 1.0, 1.0] },
];

export type Box = [number, number, number, number];

/** A region given as fractions of the card, mapped into an image where the card occupies
 * cardBox (the customer images keep a background margin around the card). */
export function inImage(box: Box, cardBox: Box = [0, 0, 1, 1]): Box {
  const [cx0, cy0, cx1, cy1] = cardBox;
  const cw = cx1 - cx0;
  const ch = cy1 - cy0;
  return [cx0 + box[0] * cw, cy0 + box[1] * ch, cx0 + box[2] * cw, cy0 + box[3] * ch];
}

export function regionStyle(src: string, cardRegion: Box, cardBox: Box = [0, 0, 1, 1]) {
  const [x0, y0, x1, y1] = inImage(cardRegion, cardBox);
  const w = x1 - x0;
  const h = y1 - y0;
  const aw = cardRegion[2] - cardRegion[0];
  const ah = cardRegion[3] - cardRegion[1];
  return {
    backgroundImage: `url("${src}")`,
    backgroundSize: `${100 / w}% ${100 / h}%`,
    backgroundPosition: `${w >= 1 ? 0 : (x0 / (1 - w)) * 100}% ${h >= 1 ? 0 : (y0 / (1 - h)) * 100}%`,
    aspectRatio: `${(aw * 63) / (ah * 88)}`,
  };
}

export interface View {
  scale: number;
  x: number; // translate in % of container
  y: number;
}

export function useViewer() {
  const [view, setView] = useState<View>({ scale: 1, x: 0, y: 0 });
  const toggleZoom = useCallback(() => setView((v) => (v.scale > 1 ? { scale: 1, x: 0, y: 0 } : { scale: 2.5, x: 0, y: 0 })), []);
  const focus = useCallback((box: [number, number, number, number]) => {
    const [x0, y0, x1, y1] = box;
    const scale = Math.min(6, 0.9 / Math.max(x1 - x0, (y1 - y0) * 1.0));
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    setView({ scale, x: (0.5 - cx) * 100 * scale, y: (0.5 - cy) * 100 * scale });
  }, []);
  const reset = useCallback(() => setView({ scale: 1, x: 0, y: 0 }), []);
  return { view, setView, toggleZoom, focus, reset };
}

