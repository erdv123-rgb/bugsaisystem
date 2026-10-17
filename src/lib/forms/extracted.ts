/**
 * A value read from a scanned form (OCR), with how sure the reader was (0-1): the model's own
 * rating, not a measured accuracy. A free-text value may also carry a suggested correction
 * (spelling, construction abbreviations written out); it never replaces the value by itself.
 */
export type Extracted = { value: string; confidence: number; suggestion?: string };

/** Below this confidence a value is flagged for review instead of being trusted. */
export const REVIEW_THRESHOLD = 0.8;

export const read = (value: string, confidence = 0.97): Extracted => ({ value, confidence });
