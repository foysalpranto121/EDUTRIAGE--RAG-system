import { FlaskRound } from "lucide-react";
import { Callout } from "@/components/ui/misc";
import { isMockMode } from "@/lib/utils";

/** Shown wherever synthetic metrics could be mistaken for real results. */
export function MockMetricsNotice({ className }: { className?: string }) {
  if (!isMockMode) return null;
  return (
    <Callout tone="amber" icon={FlaskRound} className={className} title="Synthetic sample data">
      These numbers come from the in-browser mock API so the UI can be built before the backend exists. They are not
      experimental results. Don't use them in the paper.
    </Callout>
  );
}

export const GENERATORS = [
  { value: "qwen2.5-3b-instruct-q4_k_m", label: "Qwen2.5-3B-Instruct · Q4_K_M", description: "Primary generator · ~2.0 GB VRAM" },
  { value: "llama-3.2-3b-instruct-q4_k_m", label: "Llama-3.2-3B-Instruct · Q4_K_M", description: "Second family · ~2.0 GB VRAM" },
  { value: "qwen2.5-1.5b-instruct-q4_k_m", label: "Qwen2.5-1.5B-Instruct · Q4_K_M", description: "Scale study · ~1.0 GB VRAM" },
  { value: "qwen3-4b-instruct-q4_k_m", label: "Qwen3-4B-Instruct · Q4_K_M", description: "Scale study · ~3.3 GB VRAM, verifier on CPU" },
];
