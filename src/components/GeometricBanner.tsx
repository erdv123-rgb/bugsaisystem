// Decorative banner at the top of every signed-in page: a strip of square tiles with simple
// shapes (stripes, circles, triangles, dots) in the brand colours. Purely visual (aria-hidden).
// Each tile is a 100×100 SVG; the strip shows as many tiles as fit and crops the rest.
import type { ReactNode } from "react";

const DARK = "var(--brand-dark)";
const GREEN = "var(--brand)";
const MID = "var(--brand-mid)";
const YELLOW = "var(--brand-yellow)";
const CREAM = "var(--brand-cream)";
const PALE = "#eef0ea";

type Tile = { bg: string; shape: (key: string) => ReactNode };

const stripes = (color: string) => function Stripes(key: string) {
  return (
  <g key={key}>
    <defs>
      <pattern id={`stripes-${key}`} width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="8" height="16" fill={color} />
      </pattern>
    </defs>
    <rect width="100" height="100" fill={`url(#stripes-${key})`} />
  </g>
  );
};

const TILES: Tile[] = [
  { bg: DARK, shape: () => null },
  { bg: YELLOW, shape: stripes(DARK) },
  { bg: CREAM, shape: (key) => <circle key={key} cx="50" cy="50" r="30" fill={GREEN} /> },
  { bg: PALE, shape: (key) => <polygon key={key} points="0,0 100,0 0,100" fill={YELLOW} /> },
  { bg: YELLOW, shape: (key) => <polygon key={key} points="50,18 84,82 16,82" fill={DARK} /> },
  { bg: CREAM, shape: (key) => <path key={key} d="M0 100 A100 100 0 0 0 100 0 L100 100 Z" fill={MID} /> },
  {
    bg: CREAM,
    shape: (key) => (
      <g key={key} fill={DARK}>
        {[12, 34, 56, 78].flatMap((y) => [12, 34, 56, 78].map((x) => <circle key={`${x}-${y}`} cx={x + 2} cy={y + 2} r="5" />))}
      </g>
    ),
  },
  { bg: GREEN, shape: (key) => <path key={key} d="M0 100 L0 70 A50 30 0 0 1 100 70 L100 100 Z" fill={CREAM} /> },
  { bg: DARK, shape: () => null },
  { bg: CREAM, shape: (key) => <circle key={key} cx="50" cy="50" r="30" fill={GREEN} /> },
  { bg: YELLOW, shape: stripes(DARK) },
  { bg: YELLOW, shape: (key) => <polygon key={key} points="50,18 84,82 16,82" fill={DARK} /> },
];

export default function GeometricBanner() {
  return (
    <div className="geo-banner" aria-hidden="true">
      {TILES.map((tile, index) => (
        <svg key={index} className="geo-tile" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice" focusable="false">
          <rect width="100" height="100" fill={tile.bg} />
          {tile.shape(`t${index}`)}
        </svg>
      ))}
    </div>
  );
}
