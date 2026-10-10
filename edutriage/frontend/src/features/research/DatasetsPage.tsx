import * as React from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Database, FileUp, Upload } from "lucide-react";
import { ApiError, errorMessage } from "@/api/client";
import { useCorpusVersions, useDatasets, useImportDataset } from "@/api/queries";
import type { Slice, Split } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { SLICE_META, SliceBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select } from "@/components/ui/form-controls";
import { Field, Input } from "@/components/ui/input";
import { CodeBlock, EmptyState, PageHeader, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatNumber, timeAgo } from "@/lib/utils";

const EXAMPLE = `{"external_id": "fp-0001", "question": "Why does the Moon make its own light?",
 "options": [], "gold_answer": "Correct the premise", "lesson": "The Moon",
 "is_answerable": true, "has_false_premise": true,
 "false_premise_statement": "The Moon makes its own light."}`;

function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { data: corpora } = useCorpusVersions();
  const imp = useImportDataset();
  const [name, setName] = React.useState("");
  const [slice, setSlice] = React.useState<Slice>("S1");
  const [split, setSplit] = React.useState<Split>("test");
  const [corpus, setCorpus] = React.useState<string>();
  const [file, setFile] = React.useState<File | null>(null);
  const [errors, setErrors] = React.useState<Record<string, string>>({});
  const fileRef = React.useRef<HTMLInputElement>(null);

  function submit() {
    const form = new FormData();
    form.append("name", name);
    form.append("slice", slice);
    form.append("split", split);
    form.append("corpus", corpora?.find((c) => String(c.id) === corpus)?.name ?? "TQA full · v1");
    if (file) form.append("file", file);
    imp.mutate(form, {
      onSuccess: (d) => {
        toast.success("Dataset imported", { description: `${formatNumber(d.item_count)} items in ${d.name}.` });
        onOpenChange(false);
        setName("");
        setFile(null);
      },
      onError: (e) => {
        if (e instanceof ApiError) setErrors(Object.fromEntries(Object.entries(e.fieldErrors).map(([k, v]) => [k, v[0]])));
        toast.error(errorMessage(e));
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Import a dataset</DialogTitle>
          <DialogDescription>Upload a JSONL file (one item per line) or a CSV with a header row.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Field label="Name" htmlFor="ds-name" error={errors.name}>
            <Input id="ds-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. EduRel S3 · False premise · v2" aria-invalid={!!errors.name} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Slice" htmlFor="ds-slice">
              <Select id="ds-slice" value={slice} onValueChange={(v) => setSlice(v as Slice)} options={(Object.keys(SLICE_META) as Slice[]).map((s) => ({ value: s, label: `${s} · ${SLICE_META[s].label}` }))} />
            </Field>
            <Field label="Split" htmlFor="ds-split">
              <Select id="ds-split" value={split} onValueChange={(v) => setSplit(v as Split)} options={["test", "dev", "calibration", "train"].map((s) => ({ value: s, label: s }))} />
            </Field>
            <Field label="Corpus version" htmlFor="ds-corpus">
              <Select id="ds-corpus" value={corpus} onValueChange={setCorpus} options={(corpora ?? []).map((c) => ({ value: String(c.id), label: c.name }))} placeholder="Choose…" />
            </Field>
          </div>
          <Field label="File" htmlFor="ds-file" error={errors.file}>
            <div className="flex items-center gap-3">
              <Button type="button" variant="secondary" size="sm" onClick={() => fileRef.current?.click()}>
                <FileUp />
                Choose file
              </Button>
              <span className="truncate text-[13px] text-muted-foreground">{file ? file.name : "No file chosen"}</span>
              <input id="ds-file" ref={fileRef} type="file" accept=".jsonl,.json,.csv" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </div>
          </Field>
          <div className="grid gap-1.5">
            <p className="text-xs font-medium text-muted-foreground">Expected fields (one JSON object per line)</p>
            <CodeBlock value={EXAMPLE} />
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} loading={imp.isPending}>
            Import
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function DatasetsPage() {
  usePageMeta([{ label: "Datasets" }]);
  const { data, isLoading } = useDatasets();
  const [open, setOpen] = React.useState(false);
  const navigate = useNavigate();
  const testSets = (data ?? []).filter((d) => d.split === "test");

  return (
    <PageContainer wide>
      <PageHeader
        title="Datasets"
        description="The EduRel evaluation suite and the splits used to train triage and calibrate the release gate."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Upload />
            Import dataset
          </Button>
        }
      />
      {isLoading ? (
        <Skeleton className="mt-6 h-96 w-full" />
      ) : !data?.length ? (
        <EmptyState className="mt-6" icon={Database} title="No datasets" description="Import EduRel slices to start running experiments." />
      ) : (
        <>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {testSets.map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={() => navigate(`/research/datasets/${d.id}`)}
                className="group grid gap-2 rounded-lg border border-border bg-background p-4 text-left shadow-sm transition-colors hover:border-border-strong"
              >
                <div className="flex items-center justify-between">
                  <SliceBadge slice={d.slice} />
                  <span className="tabular text-xs text-muted-foreground">{formatNumber(d.item_count)}</span>
                </div>
                <p className="text-[13px] font-semibold">{SLICE_META[d.slice].label}</p>
                <p className="line-clamp-2 text-xs text-muted-foreground">{d.description}</p>
              </button>
            ))}
          </div>
          <TableContainer className="mt-6">
            <Table>
              <THead>
                <TR>
                  <TH className="w-full">Dataset</TH>
                  <TH>Slice</TH>
                  <TH>Split</TH>
                  <TH className="text-right">Items</TH>
                  <TH>Corpus version</TH>
                  <TH className="text-right">Added</TH>
                </TR>
              </THead>
              <TBody>
                {data.map((d) => (
                  <TR key={d.id} interactive tabIndex={0} onClick={() => navigate(`/research/datasets/${d.id}`)} onKeyDown={(e) => e.key === "Enter" && navigate(`/research/datasets/${d.id}`)}>
                    <TD>
                      <p className="font-medium">{d.name}</p>
                      <p className="text-xs text-muted-foreground">{d.source}</p>
                    </TD>
                    <TD>{d.split === "test" ? <SliceBadge slice={d.slice} /> : <span className="text-xs text-faint">Mixed</span>}</TD>
                    <TD>
                      <Badge tone={d.split === "test" ? "blue" : "gray"}>{d.split}</Badge>
                    </TD>
                    <TD className="tabular text-right">{formatNumber(d.item_count)}</TD>
                    <TD className="whitespace-nowrap text-muted-foreground">{d.corpus_version}</TD>
                    <TD className="whitespace-nowrap text-right text-muted-foreground">{timeAgo(d.created_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
        </>
      )}
      <ImportDialog open={open} onOpenChange={setOpen} />
    </PageContainer>
  );
}
