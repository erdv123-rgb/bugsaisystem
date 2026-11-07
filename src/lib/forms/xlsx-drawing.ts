// Server-side only: the parts of an .xlsx file that exceljs does not read — the theme colors and
// each sheet's drawing (shapes, connector arrows, text boxes and pictures) — read from the file's
// own XML. Positions stay as cell anchors (column/row + offset in px) so they line up with the
// cells however the grid is drawn. Gradients become their first color; effects (shadow, glow)
// and arcs in freeform shapes are left out.
import JSZip from "jszip";

type Xml = { name: string; attrs: Record<string, string>; children: Xml[]; text: string };

export type Anchor = { col: number; colOff: number; row: number; rowOff: number };
export type LineEnd = { type: string; size: number };
export type Line = { color: string; width: number; dash?: string; head?: LineEnd; tail?: LineEnd };
export type TextRun = { text: string; size: number; bold: boolean; italic: boolean; underline: boolean; color: string };
export type Paragraph = { align: "left" | "center" | "right" | "justify"; runs: TextRun[]; size: number };
export type ShapeText = { anchor: "top" | "middle" | "bottom"; wrap: boolean; clip: boolean; insets: [number, number, number, number]; paragraphs: Paragraph[] };
export type Drawing = {
  kind: "shape" | "picture";
  from: Anchor;
  /** Absent for a one-cell anchor: `size` (px) gives the extent. */
  to?: Anchor;
  size?: { width: number; height: number };
  rotation: number;
  flipH: boolean;
  flipV: boolean;
  /** Preset geometry name ("rect", "ellipse", "straightConnector1"…) or "custom". */
  geometry: string;
  /** Custom geometry as SVG paths in a `w` × `h` box, scaled to the shape. */
  paths?: { d: string; w: number; h: number; fill: boolean; stroke: boolean }[];
  fill?: string;
  line?: Line;
  text?: ShapeText;
  /** Picture as a data: URL. */
  image?: string;
};
/** Theme colors by scheme name (dk1, lt1, accent1…). */
export type Theme = Record<string, string>;

const EMU_PER_PX = 9525;
const OFFICE_THEME: Theme = {
  dk1: "#000000", lt1: "#ffffff", dk2: "#44546a", lt2: "#e7e6e6", accent1: "#4472c4", accent2: "#ed7d31",
  accent3: "#a5a5a5", accent4: "#ffc000", accent5: "#5b9bd5", accent6: "#70ad47", hlink: "#0563c1", folHlink: "#954f72",
};
const SCHEME_ALIASES: Record<string, string> = { tx1: "dk1", bg1: "lt1", tx2: "dk2", bg2: "lt2" };
/** Line widths (EMU) of the theme's line styles 1–3, used when a shape names a style but no width. */
const DEFAULT_LINE_WIDTHS = [9525, 25400, 38100];

export type XlsxExtras = { theme: Theme; drawings: Map<string, Drawing[]> };

/** Theme colors and, per sheet name, the sheet's drawings. */
export async function readXlsxExtras(buffer: Buffer): Promise<XlsxExtras> {
  const zip = await JSZip.loadAsync(buffer);
  const read = async (file: string) => {
    const entry = zip.file(file);
    return entry ? parseXml(await entry.async("string")) : null;
  };
  const workbookRels = await readRels(read, "xl/workbook.xml");
  const themePath = [...workbookRels.values()].find((rel) => rel.type.endsWith("/theme"))?.target;
  const themeXml = themePath ? await read(themePath) : null;
  const theme = themeXml ? readTheme(themeXml) : OFFICE_THEME;
  const lineWidths = themeXml ? find(themeXml, "lnStyleLst")?.children.map((ln) => Number(ln.attrs.w) || 9525) ?? DEFAULT_LINE_WIDTHS : DEFAULT_LINE_WIDTHS;

  const drawings = new Map<string, Drawing[]>();
  const workbook = await read("xl/workbook.xml");
  for (const sheet of workbook ? findAll(workbook, "sheet") : []) {
    const sheetPath = workbookRels.get(sheet.attrs["r:id"])?.target;
    if (!sheetPath) continue;
    const drawingPath = [...(await readRels(read, sheetPath)).values()].find((rel) => rel.type.endsWith("/drawing"))?.target;
    const drawingXml = drawingPath ? await read(drawingPath) : null;
    if (!drawingPath || !drawingXml) continue;
    const images = new Map<string, string>();
    for (const [id, rel] of await readRels(read, drawingPath)) {
      const data = rel.type.endsWith("/image") ? await zip.file(rel.target)?.async("base64") : undefined;
      if (data) images.set(id, `data:${imageType(rel.target)};base64,${data}`);
    }
    const context: Context = { theme, lineWidths, images };
    const anchors = find(drawingXml, "wsDr")?.children ?? [];
    drawings.set(sheet.attrs.name, anchors.flatMap((anchor) => readAnchor(anchor, context)));
  }
  return { theme, drawings };
}

type Context = { theme: Theme; lineWidths: number[]; images: Map<string, string> };

function readAnchor(anchor: Xml, context: Context): Drawing[] {
  if (!["twoCellAnchor", "oneCellAnchor", "absoluteAnchor"].includes(anchor.name)) return [];
  const from = anchor.name === "absoluteAnchor" ? absolutePosition(child(anchor, "pos")) : cellAnchor(child(anchor, "from"));
  const to = anchor.name === "twoCellAnchor" ? cellAnchor(child(anchor, "to")) : undefined;
  const ext = child(anchor, "ext");
  const size = ext ? { width: Number(ext.attrs.cx) / EMU_PER_PX, height: Number(ext.attrs.cy) / EMU_PER_PX } : undefined;
  // Groups are flattened; their members carry their own anchors only in the group's frame, so they are skipped.
  return anchor.children.flatMap((element) => {
    const drawing = readElement(element, context);
    return drawing ? [{ ...drawing, from, to, size: to ? undefined : size }] : [];
  });
}

function readElement(element: Xml, context: Context): Omit<Drawing, "from" | "to" | "size"> | null {
  if (!["sp", "cxnSp", "pic"].includes(element.name)) return null;
  const spPr = child(element, "spPr");
  const style = child(element, "style");
  const xfrm = spPr && child(spPr, "xfrm");
  const prstGeom = spPr && child(spPr, "prstGeom");
  const custGeom = spPr && child(spPr, "custGeom");
  const base = {
    rotation: Number(xfrm?.attrs.rot ?? 0) / 60000,
    flipH: xfrm?.attrs.flipH === "1",
    flipV: xfrm?.attrs.flipV === "1",
    geometry: custGeom ? "custom" : prstGeom?.attrs.prst ?? "rect",
    paths: custGeom ? customPaths(custGeom) : undefined,
    line: readLine(spPr, style, context),
  };
  if (element.name === "pic") {
    const embed = find(element, "blip")?.attrs["r:embed"];
    const image = embed ? context.images.get(embed) : undefined;
    return image ? { ...base, kind: "picture", image, line: spPr && child(spPr, "ln") ? base.line : undefined } : null;
  }
  return { ...base, kind: "shape", fill: readFill(spPr, style, context.theme), text: readText(child(element, "txBody"), style, context.theme) };
}

function cellAnchor(node?: Xml): Anchor {
  const value = (name: string) => Number(node && child(node, name)?.text) || 0;
  return { col: value("col"), colOff: value("colOff") / EMU_PER_PX, row: value("row"), rowOff: value("rowOff") / EMU_PER_PX };
}

/** An absolute position as offsets from cell A1. */
function absolutePosition(node?: Xml): Anchor {
  return { col: 0, colOff: Number(node?.attrs.x ?? 0) / EMU_PER_PX, row: 0, rowOff: Number(node?.attrs.y ?? 0) / EMU_PER_PX };
}

function readFill(spPr: Xml | undefined, style: Xml | undefined, theme: Theme): string | undefined {
  const own = spPr && spPr.children.find((node) => node.name.endsWith("Fill"));
  if (own) return fillColor(own, theme);
  const ref = style && child(style, "fillRef");
  return ref && Number(ref.attrs.idx) > 0 ? colorOf(ref, theme) : undefined;
}

function fillColor(fill: Xml, theme: Theme, placeholder?: string): string | undefined {
  if (fill.name === "solidFill") return colorOf(fill, theme, placeholder);
  if (fill.name === "gradFill") return colorOf(find(fill, "gs") ?? fill, theme, placeholder);
  if (fill.name === "pattFill") return colorOf(child(fill, "fgClr") ?? fill, theme, placeholder);
  return undefined;
}

function readLine(spPr: Xml | undefined, style: Xml | undefined, context: Context): Line | undefined {
  const ln = spPr && child(spPr, "ln");
  const ref = style && child(style, "lnRef");
  const refIndex = Number(ref?.attrs.idx ?? 0);
  const refColor = ref && refIndex > 0 ? colorOf(ref, context.theme) : undefined;
  const ownFill = ln?.children.find((node) => node.name.endsWith("Fill"));
  const color = ownFill ? fillColor(ownFill, context.theme, refColor) : refColor;
  if (!color) return undefined;
  const width = Number(ln?.attrs.w) || context.lineWidths[refIndex - 1] || 9525;
  const end = (name: string): LineEnd | undefined => {
    const node = ln && child(ln, name);
    if (!node || !node.attrs.type || node.attrs.type === "none") return undefined;
    const scale = (value?: string) => (value === "sm" ? 2 : value === "lg" ? 5 : 3);
    return { type: node.attrs.type, size: (scale(node.attrs.w) + scale(node.attrs.len)) / 2 };
  };
  return { color, width: Math.max(width / EMU_PER_PX, 0.75), dash: ln && child(ln, "prstDash")?.attrs.val, head: end("headEnd"), tail: end("tailEnd") };
}

function readText(txBody: Xml | undefined, style: Xml | undefined, theme: Theme): ShapeText | undefined {
  if (!txBody) return undefined;
  const fontRef = style && child(style, "fontRef");
  const defaultColor = (fontRef && colorOf(fontRef, theme)) ?? theme.dk1;
  const paragraphs = children(txBody, "p").map((p): Paragraph => {
    const algn = p.children.find((node) => node.name === "pPr")?.attrs.algn;
    const runs = p.children.filter((node) => node.name === "r" || node.name === "fld" || node.name === "br").map((node): TextRun => {
      const rPr = child(node, "rPr");
      const fill = rPr && child(rPr, "solidFill");
      return {
        text: node.name === "br" ? "\n" : child(node, "t")?.text ?? "",
        size: Number(rPr?.attrs.sz ?? 1100) / 100,
        bold: rPr?.attrs.b === "1",
        italic: rPr?.attrs.i === "1",
        underline: !!rPr?.attrs.u && rPr.attrs.u !== "none",
        color: (fill && colorOf(fill, theme)) ?? defaultColor,
      };
    });
    const end = child(p, "endParaRPr");
    return {
      align: algn === "ctr" ? "center" : algn === "r" ? "right" : algn === "just" ? "justify" : "left",
      runs,
      size: Math.max(Number(end?.attrs.sz ?? 1100) / 100, ...runs.map((run) => run.size)),
    };
  });
  if (!paragraphs.some((p) => p.runs.some((run) => run.text.trim()))) return undefined;
  const bodyPr = child(txBody, "bodyPr");
  const inset = (name: string, fallback: number) => Number(bodyPr?.attrs[name] ?? fallback) / EMU_PER_PX;
  return {
    anchor: bodyPr?.attrs.anchor === "ctr" ? "middle" : bodyPr?.attrs.anchor === "b" ? "bottom" : "top",
    wrap: bodyPr?.attrs.wrap !== "none",
    clip: bodyPr?.attrs.vertOverflow === "clip",
    insets: [inset("tIns", 45720), inset("rIns", 91440), inset("bIns", 45720), inset("lIns", 91440)],
    paragraphs,
  };
}

/** Freeform paths as SVG path data in each path's own coordinate box. */
function customPaths(custGeom: Xml): Drawing["paths"] {
  return findAll(custGeom, "path").map((path) => {
    const point = (node: Xml) => `${Number(node.attrs.x) || 0} ${Number(node.attrs.y) || 0}`;
    const d = path.children.map((command) => {
      const points = children(command, "pt").map(point);
      if (command.name === "moveTo") return `M${points[0]}`;
      if (command.name === "lnTo") return `L${points[0]}`;
      if (command.name === "cubicBezTo") return `C${points.join(" ")}`;
      if (command.name === "quadBezTo") return `Q${points.join(" ")}`;
      if (command.name === "close") return "Z";
      return "";
    }).join("");
    return { d, w: Number(path.attrs.w) || 1, h: Number(path.attrs.h) || 1, fill: path.attrs.fill !== "none", stroke: path.attrs.stroke !== "0" && path.attrs.stroke !== "false" };
  });
}

function readTheme(themeXml: Xml): Theme {
  const scheme = find(themeXml, "clrScheme");
  const theme: Theme = { ...OFFICE_THEME };
  for (const entry of scheme?.children ?? []) {
    const value = entry.children[0];
    const hex = value?.name === "sysClr" ? value.attrs.lastClr : value?.attrs.val;
    if (hex && /^[0-9a-f]{6}$/i.test(hex)) theme[entry.name] = `#${hex.toLowerCase()}`;
  }
  return theme;
}

/** Color named by the first color child of `node`, with its modifiers (lumMod, shade, tint…). */
function colorOf(node: Xml, theme: Theme, placeholder?: string): string | undefined {
  const color = node.children.find((c) => c.name.endsWith("Clr"));
  if (!color) return undefined;
  let hex: string | undefined;
  if (color.name === "srgbClr") hex = `#${color.attrs.val}`;
  else if (color.name === "sysClr") hex = `#${color.attrs.lastClr ?? "000000"}`;
  else if (color.name === "prstClr") hex = PRESET_COLORS[color.attrs.val];
  else if (color.name === "schemeClr") hex = color.attrs.val === "phClr" ? placeholder : theme[SCHEME_ALIASES[color.attrs.val] ?? color.attrs.val];
  if (!hex) return undefined;
  let [h, s, l] = toHsl(hex);
  let alpha = 1;
  let rgb: [number, number, number] | null = null;
  for (const mod of color.children) {
    const value = Number(mod.attrs.val) / 100000;
    if (mod.name === "lumMod") l *= value;
    else if (mod.name === "lumOff") l += value;
    else if (mod.name === "satMod") s *= value;
    else if (mod.name === "alpha") alpha = value;
    else if (mod.name === "shade" || mod.name === "tint") {
      const [r, g, b] = rgb ?? fromHsl(h, s, l);
      rgb = mod.name === "shade" ? [r * value, g * value, b * value] : [r + (255 - r) * (1 - value), g + (255 - g) * (1 - value), b + (255 - b) * (1 - value)];
      [h, s, l] = toHsl(rgbHex(rgb));
      rgb = null;
    }
  }
  const out = rgbHex(fromHsl(h, Math.min(s, 1), Math.min(Math.max(l, 0), 1)));
  return alpha < 1 ? `${out}${Math.round(alpha * 255).toString(16).padStart(2, "0")}` : out;
}

const PRESET_COLORS: Record<string, string> = { black: "#000000", white: "#ffffff", red: "#ff0000", green: "#008000", blue: "#0000ff", yellow: "#ffff00", gray: "#808080" };

/** Excel's tint (−1…1) applied to a hex color: darker toward black, lighter toward white (in HSL). */
export function applyTint(hex: string, tint = 0): string {
  if (!tint) return hex;
  const [h, s, l] = toHsl(hex);
  return rgbHex(fromHsl(h, s, tint < 0 ? l * (1 + tint) : l * (1 - tint) + tint));
}

function toHsl(hex: string): [number, number, number] {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, s, l];
}

function fromHsl(h: number, s: number, l: number): [number, number, number] {
  if (s === 0) return [l * 255, l * 255, l * 255];
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const channel = (t: number) => {
    const x = t < 0 ? t + 1 : t > 1 ? t - 1 : t;
    const v = x < 1 / 6 ? p + (q - p) * 6 * x : x < 1 / 2 ? q : x < 2 / 3 ? p + (q - p) * (2 / 3 - x) * 6 : p;
    return v * 255;
  };
  return [channel(h + 1 / 3), channel(h), channel(h - 1 / 3)];
}

function rgbHex(rgb: [number, number, number]): string {
  return `#${rgb.map((v) => Math.round(Math.min(Math.max(v, 0), 255)).toString(16).padStart(2, "0")).join("")}`;
}

function imageType(file: string): string {
  const ext = file.split(".").pop()?.toLowerCase();
  return ext === "jpg" || ext === "jpeg" ? "image/jpeg" : ext === "svg" ? "image/svg+xml" : `image/${ext}`;
}

type Rel = { type: string; target: string };

/** Relationships of a part (`xl/workbook.xml` → `xl/_rels/workbook.xml.rels`), targets resolved to zip paths. */
async function readRels(read: (file: string) => Promise<Xml | null>, part: string): Promise<Map<string, Rel>> {
  const dir = part.slice(0, part.lastIndexOf("/") + 1);
  const xml = await read(`${dir}_rels/${part.slice(dir.length)}.rels`);
  const rels = new Map<string, Rel>();
  for (const rel of xml ? findAll(xml, "Relationship") : []) {
    if (rel.attrs.TargetMode === "External") continue;
    rels.set(rel.attrs.Id, { type: rel.attrs.Type, target: resolvePath(dir, rel.attrs.Target) });
  }
  return rels;
}

function resolvePath(dir: string, target: string): string {
  const parts = (target.startsWith("/") ? target.slice(1) : dir + target).split("/");
  const out: string[] = [];
  for (const part of parts) {
    if (part === "..") out.pop();
    else if (part !== ".") out.push(part);
  }
  return out.join("/");
}

// A small XML reader for the package parts: element names lose their namespace prefix
// (attributes keep theirs, e.g. "r:id"); comments and processing instructions are dropped.
function parseXml(source: string): Xml {
  const root: Xml = { name: "#root", attrs: {}, children: [], text: "" };
  const stack = [root];
  const token = /<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!\[CDATA\[([\s\S]*?)\]\]>|<\/[^>]+>|<([^\s/>]+)([^>]*?)(\/?)>|([^<]+)/g;
  for (let match = token.exec(source); match; match = token.exec(source)) {
    const [whole, cdata, tag, attrText, selfClosing, text] = match;
    const top = stack[stack.length - 1];
    if (cdata !== undefined) top.text += cdata;
    else if (text !== undefined) top.text += decode(text);
    else if (tag) {
      const node: Xml = { name: tag.slice(tag.indexOf(":") + 1), attrs: {}, children: [], text: "" };
      for (const [, key, , value1, value2] of attrText.matchAll(/([^\s=]+)\s*=\s*("([^"]*)"|'([^']*)')/g)) node.attrs[key] = decode(value1 ?? value2);
      top.children.push(node);
      if (!selfClosing) stack.push(node);
    } else if (whole.startsWith("</") && stack.length > 1) stack.pop();
  }
  return root;
}

function decode(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos);/gi, (_, entity: string) => {
    if (entity[0] === "#") return String.fromCodePoint(entity[1] === "x" || entity[1] === "X" ? parseInt(entity.slice(2), 16) : Number(entity.slice(1)));
    return { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" }[entity.toLowerCase()] ?? "";
  });
}

function child(node: Xml, name: string): Xml | undefined {
  return node.children.find((c) => c.name === name);
}

function children(node: Xml, name: string): Xml[] {
  return node.children.filter((c) => c.name === name);
}

function find(node: Xml, name: string): Xml | undefined {
  for (const c of node.children) {
    if (c.name === name) return c;
    const found = find(c, name);
    if (found) return found;
  }
  return undefined;
}

function findAll(node: Xml, name: string, out: Xml[] = []): Xml[] {
  for (const c of node.children) {
    if (c.name === name) out.push(c);
    else findAll(c, name, out);
  }
  return out;
}
