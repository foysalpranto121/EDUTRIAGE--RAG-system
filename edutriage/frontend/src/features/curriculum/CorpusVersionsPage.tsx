import * as React from "react";
import { toast } from "sonner";
import { Hammer, Layers, Plus } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useBuildIndex, useCorpusVersions, useCreateCorpusVersion, useTextbooks } from "@/api/queries";
import type { CorpusVersion } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Checkbox, Segmented } from "@/components/ui/form-controls";
import { Field, Input, Label } from "@/components/ui/input";
import { Callout, EmptyState, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatDateTime, formatNumber } from "@/lib/utils";

function StatusCell({ c }: { c: CorpusVersion }) {
  if (c.status === "building") {
    return (
      <div className="grid w-28 gap-1.5">
        <Badge tone="blue" dot pulse>
          Building {c.build_progress}%
        </Badge>
        <Progress value={c.build_progress} tone="blue" label="Index build progress" />
      </div>
    );
  }
  if (c.status === "ready") return <Badge tone="green" dot>Ready</Badge>;
  if (c.status === "failed") return <Badge tone="red" dot>Failed</Badge>;
  return <Badge tone="gray" dot>Draft · not indexed</Badge>;
}

function NewVersionDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { data: textbooks } = useTextbooks();
  const create = useCreateCorpusVersion();
  const [name, setName] = React.useState("");
  const [selected, setSelected] = React.useState<number[]>([]);
  const [holdOut, setHoldOut] = React.useState<"0" | "10" | "20">("0");
  const [nameError, setNameError] = React.useState<string>();

  function submit() {
    if (!name.trim()) return setNameError("Enter a name.");
    if (!selected.length) return toast.error("Choose at least one textbook.");
    create.mutate(
      { name, textbook_ids: selected, held_out_percent: Number(holdOut) },
      {
        onSuccess: () => {
          toast.success("Corpus version created", { description: "Build its index before using it in experiments." });
          onOpenChange(false);
          setName("");
          setSelected([]);
          setHoldOut("0");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New corpus version</DialogTitle>
          <DialogDescription>A frozen snapshot of textbooks to index. Experiments record which version they used.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Field label="Name" htmlFor="cv-name" error={nameError}>
            <Input id="cv-name" value={name} onChange={(e) => { setName(e.target.value); setNameError(undefined); }} placeholder="e.g. TQA S4 hold-out 10% · v2" aria-invalid={!!nameError} />
          </Field>
          <div className="grid gap-2">
            <Label>Textbooks</Label>
            <div className="grid gap-1 rounded-lg border border-border p-2">
              {(textbooks ?? []).filter((t) => t.status === "ready").map((t) => (
                <label key={t.id} className="flex cursor-pointer items-center gap-3 rounded-md px-2 py-1.5 text-[13px] hover:bg-hover">
                  <Checkbox
                    checked={selected.includes(t.id)}
                    onCheckedChange={(v) => setSelected((s) => (v ? [...s, t.id] : s.filter((x) => x !== t.id)))}
                  />
                  <span className="flex-1">{t.title}</span>
                  <span className="tabular text-xs text-faint">{t.lesson_count} lessons</span>
                </label>
              ))}
            </div>
          </div>
          <div className="grid gap-2">
            <Label>Hold out lessons</Label>
            <Segmented
              value={holdOut}
              onChange={setHoldOut}
              options={[
                { value: "0", label: "None" },
                { value: "10", label: "10%" },
                { value: "20", label: "20%" },
              ]}
            />
            <p className="text-xs text-muted-foreground">
              Held-out lessons are left out of the index. Questions about them become out-of-syllabus items (EduRel S4).
            </p>
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} loading={create.isPending}>
            Create version
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function CorpusVersionsPage() {
  usePageMeta([{ label: "Corpus versions" }]);
  const { data, isLoading } = useCorpusVersions();
  const build = useBuildIndex();
  const [open, setOpen] = React.useState(false);

  return (
    <PageContainer>
      <PageHeader
        title="Corpus versions"
        description="Indexed snapshots of the curriculum. BM25 and dense (bge-small) indexes are built on the CPU."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Plus />
            New version
          </Button>
        }
      />
      <Callout tone="blue" className="mt-6" icon={Layers} title="Why versions matter">
        Every experiment stores the corpus version it searched, so results stay reproducible when textbooks change.
      </Callout>
      <div className="mt-6">
        {isLoading ? (
          <Skeleton className="h-56 w-full" />
        ) : !data?.length ? (
          <EmptyState icon={Layers} title="No corpus versions" description="Create one from your imported textbooks." />
        ) : (
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="w-full">Version</TH>
                  <TH>Status</TH>
                  <TH className="text-right">Held-out lessons</TH>
                  <TH className="text-right">Chunks</TH>
                  <TH>Embedding</TH>
                  <TH>Built</TH>
                  <TH className="text-right">
                    <span className="sr-only">Actions</span>
                  </TH>
                </TR>
              </THead>
              <TBody>
                {data.map((c) => (
                  <TR key={c.id}>
                    <TD>
                      <p className="font-medium">{c.name}</p>
                      <p className="text-xs text-muted-foreground">{c.textbooks.map((t) => t.title).join(", ")}</p>
                    </TD>
                    <TD>
                      <StatusCell c={c} />
                    </TD>
                    <TD className="tabular text-right">{c.held_out_lesson_ids.length || "—"}</TD>
                    <TD className="tabular text-right">{formatNumber(c.chunk_count)}</TD>
                    <TD className="whitespace-nowrap font-mono text-xs text-muted-foreground">{c.embedding_model}</TD>
                    <TD className="whitespace-nowrap text-muted-foreground">{formatDateTime(c.built_at)}</TD>
                    <TD className="text-right">
                      <Button
                        variant="secondary"
                        size="xs"
                        disabled={c.status === "building"}
                        loading={build.isPending && build.variables === c.id}
                        onClick={() =>
                          build.mutate(c.id, {
                            onSuccess: () => toast.success("Index build started"),
                            onError: (e) => toast.error(errorMessage(e)),
                          })
                        }
                      >
                        <Hammer />
                        {c.status === "ready" ? "Rebuild" : "Build index"}
                      </Button>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
        )}
      </div>
      <NewVersionDialog open={open} onOpenChange={setOpen} />
    </PageContainer>
  );
}
