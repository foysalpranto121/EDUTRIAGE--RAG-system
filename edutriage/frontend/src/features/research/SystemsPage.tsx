import * as React from "react";
import { toast } from "sonner";
import { Gauge } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useCalibrations, useSystems, useToggleSystem } from "@/api/queries";
import type { SystemConfig, SystemKind } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { SystemKindBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/form-controls";
import { CodeBlock, KeyValue, PageHeader, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatDateTime } from "@/lib/utils";

const GROUPS: { kind: SystemKind; title: string; description: string }[] = [
  { kind: "ours", title: "Proposed system", description: "The full EduTriage pipeline." },
  { kind: "baseline", title: "Baselines", description: "B1–B9 from the proposal, all using the same generator, corpus and retriever." },
  { kind: "ablation", title: "Ablations", description: "EduTriage with one component removed or replaced." },
  { kind: "mock", title: "Development", description: "Scripted pipeline for building the UI." },
];

export default function SystemsPage() {
  usePageMeta([{ label: "Systems" }]);
  const { data, isLoading } = useSystems();
  const { data: calibrations } = useCalibrations();
  const toggle = useToggleSystem();
  const [open, setOpen] = React.useState<SystemConfig | null>(null);

  return (
    <PageContainer wide>
      <PageHeader title="Systems" description="Each system is a pipeline configuration that satisfies the same contract, so the UI never needs to know which one ran." />

      <Card className="mt-6">
        <CardHeader className="flex-row items-start justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Gauge className="size-4 text-muted-foreground" />
              Release gate calibrations
            </CardTitle>
            <CardDescription className="mt-1">Conformal thresholds λ̂ computed on the 500-item calibration split. The active one is used by EduTriage.</CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-3">
            {(calibrations ?? []).map((c) => (
              <div key={c.id} className="rounded-lg border border-border p-3.5">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-muted-foreground">α = {c.alpha.toFixed(2)}</span>
                  {c.is_active && <Badge tone="green" dot>Active</Badge>}
                </div>
                <p className="tabular mt-2 text-xl font-semibold">λ̂ = {c.lambda_hat.toFixed(2)}</p>
                <p className="mt-0.5 text-xs text-faint">
                  n = {c.n} · {formatDateTime(c.computed_at)}
                </p>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      {isLoading ? (
        <Skeleton className="mt-6 h-96 w-full" />
      ) : (
        GROUPS.map((g) => {
          const list = (data ?? []).filter((s) => s.kind === g.kind);
          if (!list.length) return null;
          return (
            <section key={g.kind} className="mt-8">
              <div className="mb-3">
                <h2 className="text-[15px] font-semibold">{g.title}</h2>
                <p className="text-[13px] text-muted-foreground">{g.description}</p>
              </div>
              <TableContainer>
                <Table>
                  <THead>
                    <TR>
                      <TH className="w-28">Key</TH>
                      <TH className="w-full">System</TH>
                      <TH className="text-right">Est. s / question</TH>
                      <TH className="text-right">Active</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {list.map((s) => (
                      <TR key={s.id} interactive onClick={() => setOpen(s)}>
                        <TD className="font-mono text-xs font-medium">{s.key}</TD>
                        <TD>
                          <p className="font-medium">{s.name}</p>
                          <p className="text-xs text-muted-foreground">{s.description}</p>
                        </TD>
                        <TD className="tabular text-right">~{s.est_seconds_per_question}</TD>
                        <TD className="text-right" onClick={(e) => e.stopPropagation()}>
                          <Switch
                            checked={s.is_active}
                            aria-label={`${s.is_active ? "Deactivate" : "Activate"} ${s.name}`}
                            onCheckedChange={(v) =>
                              toggle.mutate(
                                { id: s.id, is_active: v },
                                { onSuccess: () => toast.success(`${s.name} ${v ? "activated" : "deactivated"}`), onError: (e) => toast.error(errorMessage(e)) },
                              )
                            }
                          />
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </TableContainer>
            </section>
          );
        })
      )}

      <Sheet open={!!open} onOpenChange={(v) => !v && setOpen(null)}>
        <SheetContent>
          {open && (
            <>
              <SheetHeader>
                <SheetTitle className="flex items-center gap-2 text-base">
                  {open.name}
                  <SystemKindBadge kind={open.kind} />
                </SheetTitle>
                <SheetDescription>{open.description}</SheetDescription>
              </SheetHeader>
              <div className="grid content-start gap-5 overflow-y-auto p-5">
                <KeyValue
                  items={[
                    { label: "Key", value: <span className="font-mono text-xs">{open.key}</span> },
                    { label: "Estimated time", value: `~${open.est_seconds_per_question} s per question on the RTX 3050 Ti` },
                    { label: "Status", value: open.is_active ? "Active" : "Inactive" },
                  ]}
                />
                <div className="grid gap-1.5">
                  <p className="text-xs font-medium text-muted-foreground">Parameters</p>
                  <CodeBlock value={open.params} />
                </div>
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>
    </PageContainer>
  );
}
