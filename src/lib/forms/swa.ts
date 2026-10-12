// Statement of Work Accomplished (SWA) calculations, as used on the official form:
//   Wt.%            = item contract cost / total contract cost x 100
//   To date         = Previous + This Period
//   % (each column) = quantity done / item quantity x Wt.%
//   Cost            = quantity done x unit cost. The official sample uses the item's own
//                     unit cost (not contract cost / quantity), so it is kept when given.
//   Bal. to Date    = Wt.% - % to date, and contract cost - cost to date (may be negative)
// No imports, so the frontend tests can load it directly.

export type SwaGroupRow = { kind: "group"; label: string };

export type SwaItemRow = {
  kind: "item";
  itemNo: string;
  description: string;
  unit: string;
  quantity: number;
  /** Optional: when missing, contract cost / quantity is used. */
  unitCost?: number;
  totalContractCost: number;
  previousQty: number;
  thisPeriodQty: number;
};

export type SwaRow = SwaGroupRow | SwaItemRow;

export type SwaColumns = { previous: number; thisPeriod: number; toDate: number };

export type SwaItemResult = {
  unitCost: number;
  weight: number;
  qty: SwaColumns;
  percent: SwaColumns & { balance: number };
  cost: SwaColumns & { balance: number };
};

export type SwaTotals = {
  totalContractCost: number;
  weight: number;
  percent: SwaColumns & { balance: number };
  cost: SwaColumns & { balance: number };
};

export function computeSwa(rows: SwaRow[]): { items: (SwaItemResult | null)[]; totals: SwaTotals } {
  const grandTotal = rows.reduce((sum, row) => sum + (row.kind === "item" ? row.totalContractCost : 0), 0);
  const totals: SwaTotals = {
    totalContractCost: grandTotal,
    weight: 0,
    percent: { previous: 0, thisPeriod: 0, toDate: 0, balance: 0 },
    cost: { previous: 0, thisPeriod: 0, toDate: 0, balance: 0 },
  };

  const items = rows.map((row) => {
    if (row.kind !== "item") return null;
    const weight = grandTotal > 0 ? (row.totalContractCost / grandTotal) * 100 : 0;
    const share = (qty: number) => (row.quantity > 0 ? qty / row.quantity : 0);
    const unitCost = row.unitCost ?? (row.quantity > 0 ? row.totalContractCost / row.quantity : 0);
    const toDate = row.previousQty + row.thisPeriodQty;
    const qty = { previous: row.previousQty, thisPeriod: row.thisPeriodQty, toDate };
    const percent = {
      previous: share(qty.previous) * weight,
      thisPeriod: share(qty.thisPeriod) * weight,
      toDate: share(qty.toDate) * weight,
      balance: weight - share(qty.toDate) * weight,
    };
    const cost = {
      previous: qty.previous * unitCost,
      thisPeriod: qty.thisPeriod * unitCost,
      toDate: qty.toDate * unitCost,
      balance: row.totalContractCost - qty.toDate * unitCost,
    };

    totals.weight += weight;
    for (const key of ["previous", "thisPeriod", "toDate", "balance"] as const) {
      totals.percent[key] += percent[key];
      totals.cost[key] += cost[key];
    }
    return { unitCost, weight, qty, percent, cost };
  });

  return { items, totals };
}
