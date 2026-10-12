"use client";

import { FORM_SIGNATORIES } from "@/lib/forms/definitions";
import { REVIEW_THRESHOLD } from "@/lib/forms/extracted";
import type { FormProject, SwaData } from "@/lib/forms/form-data";
import FormDocument from "./FormDocument";
import SwaPages from "./SwaPages";

type Props = {
  /** Project values and the period's items and quantities. Without them the blank official form is shown. */
  extracted?: { project: FormProject; data: SwaData };
};

// Statement of Work Accomplished on the official SWA form.
export default function SwaDocument({ extracted }: Props) {
  const reviewItems = Object.entries(extracted?.data.lowConfidence ?? {})
    .filter(([, confidence]) => confidence < REVIEW_THRESHOLD)
    .map(([itemNo, confidence]) => ({ label: `Item ${itemNo}, quantity this period`, confidence }));

  return (
    <FormDocument signatories={FORM_SIGNATORIES.swa} hasData={extracted !== undefined} reviewItems={reviewItems}>
      <SwaPages variant="standalone" extracted={extracted} />
    </FormDocument>
  );
}
