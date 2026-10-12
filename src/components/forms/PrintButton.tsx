"use client";

// Opens the browser's print dialog (the forms have print styles).
export default function PrintButton() {
  return <button type="button" onClick={() => window.print()}>Print / Save as PDF</button>;
}
