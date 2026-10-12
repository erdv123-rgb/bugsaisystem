/** A value read from a scanned form (OCR), with how sure the reader was (0-1). */
export type Extracted = { value: string; confidence: number };

/** Below this confidence a value is flagged for review instead of being trusted. */
export const REVIEW_THRESHOLD = 0.8;

export const read = (value: string, confidence = 0.97): Extracted => ({ value, confidence });
