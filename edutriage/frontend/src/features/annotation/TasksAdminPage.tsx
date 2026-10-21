import * as React from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Plus, Tags } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useAnnotationTasks, useCreateTask, useDatasets } from "@/api/queries";
import type { AnnotationTaskType } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, Switch } from "@/components/ui/form-controls";
import { Field, Input } from "@/components/ui/input";
import { EmptyState, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatNumber, timeAgo } from "@/lib/utils";
import { BlindBadge, TASK_TYPE, TaskTypeBadge } from "./shared";

function NewTaskDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { data: datasets } = useDatasets();
  const create = useCreateTask();
  const navigate = useNavigate();
  const [title, setTitle] = React.useState("");
  const [type, setType] = React.useState<AnnotationTaskType>("response_rating");
  const [dataset, setDataset] = React.useState<string>();
  const [perAnnotator, setPerAnnotator] = React.useState("150");
  const [blind, setBlind] = React.useState(true);
  const [errors, setErrors] = React.useState<Record<string, string>>({});

  function submit() {
    const e: Record<string, string> = {};
    if (!title.trim()) e.title = "Enter a title.";
    if (!dataset) e.dataset = "Choose a source dataset.";
    const n = Number(perAnnotator);
    if (!Number.isInteger(n) || n < 1) e.per = "Enter a whole number above 0.";
    setErrors(e);
    if (Object.keys(e).length) return;
    create.mutate(
      { title, type, source_dataset_id: Number(dataset), blind, per_annotator: n },
      {
        onSuccess: (t) => {
          toast.success("Annotation task created");
          onOpenChange(false);
          navigate(`/research/annotation/${t.id}`);
        },
        onError: (err) => toast.error(errorMessage(err)),
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New annotation task</DialogTitle>
          <DialogDescription>Items are drawn from a dataset or experiment results. Blind tasks hide system names and shuffle the order.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Field label="Title" htmlFor="task-title" error={errors.title}>
            <Input id="task-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Blind response rating · round 2" aria-invalid={!!errors.title} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Task type" htmlFor="task-type">
              <Select id="task-type" value={type} onValueChange={(v) => setType(v as AnnotationTaskType)} options={(Object.keys(TASK_TYPE) as AnnotationTaskType[]).filter((t) => t !== "dataset_review").map((t) => ({ value: t, label: TASK_TYPE[t].label }))} />
            </Field>
            <Field label="Source dataset" htmlFor="task-ds" error={errors.dataset}>
              <Select id="task-ds" value={dataset} onValueChange={setDataset} options={(datasets ?? []).map((d) => ({ value: String(d.id), label: d.name }))} placeholder="Choose…" />
            </Field>
          </div>
          <Field label="Items per annotator" htmlFor="task-per" error={errors.per}>
            <Input id="task-per" type="number" className="w-32" value={perAnnotator} onChange={(e) => setPerAnnotator(e.target.value)} />
          </Field>
          <label className="flex items-center justify-between gap-3 rounded-lg border border-border p-3">
            <span>
              <span className="block text-[13px] font-medium">Blind mode</span>
              <span className="block text-xs text-muted-foreground">Recommended for response ratings to avoid bias toward a system.</span>
            </span>
            <Switch checked={blind} onCheckedChange={setBlind} aria-label="Blind mode" />
          </label>
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} loading={create.isPending}>
            Create task
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function TasksAdminPage() {
  usePageMeta([{ label: "Annotation tasks" }]);
  const { data, isLoading } = useAnnotationTasks("all");
  const [open, setOpen] = React.useState(false);
  const navigate = useNavigate();

  return (
    <PageContainer wide>
      <PageHeader
        title="Annotation tasks"
        description="Human labels, public-dataset review and research evaluation. Dataset-review queues are prepared from verified source manifests."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Plus />
            New task
          </Button>
        }
      />
      <div className="mt-6">
        {isLoading ? (
          <Skeleton className="h-72 w-full" />
        ) : !data?.length ? (
          <EmptyState icon={Tags} title="No annotation tasks" description="Create a task to start collecting labels." />
        ) : (
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="w-full">Task</TH>
                  <TH>Type</TH>
                  <TH>Status</TH>
                  <TH className="min-w-48">Annotators</TH>
                  <TH className="text-right">Items</TH>
                  <TH className="text-right">Created</TH>
                </TR>
              </THead>
              <TBody>
                {data.map((t) => {
                  const done = t.annotators.reduce((a, x) => a + x.done, 0);
                  const target = t.annotators.reduce((a, x) => a + x.target, 0) || t.my_target;
                  return (
                    <TR key={t.id} interactive tabIndex={0} onClick={() => navigate(`/research/annotation/${t.id}`)} onKeyDown={(e) => e.key === "Enter" && navigate(`/research/annotation/${t.id}`)}>
                      <TD>
                        <div className="flex items-center gap-2">
                          <span className="font-medium">{t.title}</span>
                          {t.blind && <BlindBadge />}
                        </div>
                        <p className="text-xs text-muted-foreground">{t.description}</p>
                      </TD>
                      <TD>
                        <TaskTypeBadge type={t.type} />
                      </TD>
                      <TD>
                        <Badge tone={t.status === "completed" ? "green" : t.status === "active" ? "blue" : "gray"} dot>
                          {t.status === "completed" ? "Completed" : t.status === "active" ? "Active" : "Draft"}
                        </Badge>
                      </TD>
                      <TD>
                        <div className="grid gap-1.5">
                          <Progress value={(done / Math.max(1, target)) * 100} tone={done >= target ? "green" : "default"} label="Labelling progress" />
                          <span className="tabular text-[11px] text-muted-foreground">
                            {formatNumber(done)} / {formatNumber(target)} labels · {t.annotators.length} annotator{t.annotators.length === 1 ? "" : "s"}
                          </span>
                        </div>
                      </TD>
                      <TD className="tabular text-right">{formatNumber(t.item_count)}</TD>
                      <TD className="whitespace-nowrap text-right text-muted-foreground">{timeAgo(t.created_at)}</TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          </TableContainer>
        )}
      </div>
      <NewTaskDialog open={open} onOpenChange={setOpen} />
    </PageContainer>
  );
}
