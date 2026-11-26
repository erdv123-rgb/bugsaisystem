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

