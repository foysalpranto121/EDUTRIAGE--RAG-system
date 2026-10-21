import { EyeOff } from "lucide-react";
import type { AnnotationTaskType } from "@/api/types";
import { Badge } from "@/components/ui/badge";

export const TASK_TYPE: Record<AnnotationTaskType, { label: string; tone: "blue" | "amber" | "purple" | "green" | "gray" }> = {
  premise_validation: { label: "Premise validation", tone: "blue" },
  oos_verification: { label: "Out-of-syllabus check", tone: "amber" },
  response_rating: { label: "Response rating", tone: "purple" },
  claim_support: { label: "Claim support", tone: "green" },
  judge_validation: { label: "Judge validation", tone: "gray" },
  dataset_review: { label: "Dataset review", tone: "amber" },
};

export function TaskTypeBadge({ type }: { type: AnnotationTaskType }) {
  const t = TASK_TYPE[type];
  return <Badge tone={t.tone}>{t.label}</Badge>;
}

export function BlindBadge() {
  return (
    <Badge tone="outline">
      <EyeOff />
      Blind
    </Badge>
  );
}
