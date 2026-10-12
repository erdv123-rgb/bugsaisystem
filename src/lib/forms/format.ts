// Number formats used on the official forms.

const money = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** 1,943,976.99 — negative amounts in parentheses, zero as "-" (as on the SWA). */
export function formatMoney(value: number, zero = "-"): string {
  if (Math.abs(value) < 0.005) return zero;
  const text = money.format(Math.abs(value));
  return value < 0 ? `(${text})` : text;
}

export function formatPercent(value: number, decimals = 3): string {
  return `${value.toFixed(decimals)}%`;
}

/** Quantities keep up to two decimals; blank when there is nothing to show. */
export function formatQuantity(value: number, blankWhenZero = true): string {
  if (blankWhenZero && Math.abs(value) < 1e-9) return "";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
}

/** Text from a number input; empty or invalid becomes 0. */
export function toNumber(text: string): number {
  const value = Number(text);
  return Number.isFinite(value) ? value : 0;
}
