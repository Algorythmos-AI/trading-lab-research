// The system map's layout: columns of grouped boxes, placed by arithmetic from the model (engineering-model.ts), so a
// new job or routine takes its place without anyone moving a coordinate. Pure and deterministic. The page CSP admits
// no diagram library; this is the smallest thing that keeps the boxes apart and the arrows straight.
import type { MapColumn, MapNode } from "./engineering-model";

export interface Placed<T> {
  x: number;
  y: number;
  w: number;
  h: number;
  item: T;
}

export interface PlacedColumn {
  x: number;
  y: number;
  w: number;
  h: number;
  title: string;
  note: string[];
  labels: { x: number; y: number; text: string }[];
  nodes: Placed<MapNode>[];
}

export interface Arrow {
  /** From the right edge of one column to the left edge of the next (or reversed for a column that feeds leftward). */
  x1: number;
  x2: number;
  y: number;
  label: string;
}

export interface MapLayout {
  w: number;
  h: number;
  columns: PlacedColumn[];
  arrows: Arrow[];
}

export const GEOMETRY = {
  pad: 16,
  colW: 214,
  gap: 64,
  head: 22,
  noteLine: 14,
  label: 22,
  nodeH: 38,
  nodeGap: 5,
  groupGap: 10,
  chars: 32,
} as const;

/** Greedy word wrap at `max` characters; a word longer than `max` gets a line of its own. */
export function wrap(text: string, max: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    if (!line) line = word;
    else if (line.length + 1 + word.length <= max) line += ` ${word}`;
    else {
      lines.push(line);
      line = word;
    }
  }
  if (line) lines.push(line);
  return lines;
}

/**
 * Place columns left to right. `flows[i]` labels the arrow between column i and i + 1; a label starting with "<"
 * draws that arrow right to left (the right column feeds the left one).
 */
export function layoutMap(columns: readonly MapColumn[], flows: readonly string[], g = GEOMETRY): MapLayout {
  const placed: PlacedColumn[] = [];
  const top = g.pad;
  const noteMax = Math.max(1, ...columns.map((c) => wrap(c.note, g.chars).length));
  const bodyTop = top + g.head + noteMax * g.noteLine + 12;
  let x = g.pad;
  for (const c of columns) {
    let y = bodyTop;
    const labels: PlacedColumn["labels"] = [];
    const nodes: Placed<MapNode>[] = [];
    for (const group of c.groups) {
      if (!group.nodes.length) continue;
      labels.push({ x: x + 12, y: y + 14, text: group.label });
      y += g.label;
      for (const n of group.nodes) {
        nodes.push({ x: x + 8, y, w: g.colW - 16, h: g.nodeH, item: n });
        y += g.nodeH + g.nodeGap;
      }
      y += g.groupGap;
    }
    placed.push({ x, y: top, w: g.colW, h: y - top, title: c.title, note: wrap(c.note, g.chars), labels, nodes });
    x += g.colW + g.gap;
  }
  const h = Math.max(...placed.map((c) => c.y + c.h)) + g.pad;
  for (const c of placed) c.h = h - g.pad - c.y;              // equal-height columns
  // Level with the first box of each column, below the group labels, so an arrow never runs under a label.
  const arrowY = bodyTop + g.label + g.nodeH / 2;
  const arrows: Arrow[] = [];
  for (let i = 0; i + 1 < placed.length && i < flows.length; i++) {
    const a = placed[i]!;
    const b = placed[i + 1]!;
    const left = flows[i]!.startsWith("<");
    arrows.push({ x1: left ? b.x : a.x + a.w, x2: left ? a.x + a.w : b.x, y: arrowY, label: flows[i]!.replace(/^</, "").trim() });
  }
  return { w: x - g.gap + g.pad, h, columns: placed, arrows };
}

/** Do any two boxes overlap? (For the tests: a layout must never stack one box on another.) */
export function overlaps(boxes: readonly { x: number; y: number; w: number; h: number }[]): boolean {
  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i]!;
      const b = boxes[j]!;
      if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return true;
    }
  return false;
}
