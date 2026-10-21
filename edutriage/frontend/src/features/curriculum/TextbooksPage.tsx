import * as React from "react";
import { useNavigate } from "react-router";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { toast } from "sonner";
import { BookOpen, FileUp, Plus, UploadCloud } from "lucide-react";
import { ApiError, errorMessage } from "@/api/client";
import { useImportTextbook, useIngestionJob, useTextbooks } from "@/api/queries";
import type { Textbook } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { TextbookStatusBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select } from "@/components/ui/form-controls";
import { Field, Input } from "@/components/ui/input";
import { EmptyState, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn, formatNumber, isMockMode, timeAgo } from "@/lib/utils";

const schema = z.object({
  title: z.string().trim().min(1, "Enter a title."),
  subject: z.string().trim().min(1, "Enter a subject."),
  grade_level: z.string(),
  source: z.enum(["local", "TQA", "OpenBookQA", "SciQ"]),
  license_note: z.string().trim().max(200).optional(),
});
type FormValues = z.infer<typeof schema>;

function Dropzone({ file, onFile }: { file: File | null; onFile: (f: File | null) => void }) {
  const [over, setOver] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = e.dataTransfer.files[0];
        if (f) onFile(f);
      }}
      className={cn(
        "flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-7 text-center transition-colors",
        over ? "border-foreground bg-surface" : "border-border-strong",
      )}
    >
      <UploadCloud className="size-5 text-muted-foreground" />
      {file ? (
        <p className="text-[13px] font-medium">
          {file.name} <span className="font-normal text-muted-foreground">· {Math.max(1, Math.round(file.size / 1024))} KB</span>
        </p>
      ) : (
        <p className="text-[13px] text-muted-foreground">Drag a file here, or</p>
      )}
      <Button type="button" variant="secondary" size="xs" onClick={() => inputRef.current?.click()}>
        <FileUp />
        {file ? "Choose another file" : "Choose file"}
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept=".txt,.md,text/plain,text/markdown"
        className="sr-only"
        onChange={(e) => onFile(e.target.files?.[0] ?? null)}
        aria-label="Textbook file"
      />
      <p className="text-xs text-faint">
        TXT or Markdown (.txt, .md). PDF and DOCX import is not available yet.
        {isMockMode ? " The mock API chunks supported files locally." : ""}
      </p>
    </div>
  );
}

function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const [file, setFile] = React.useState<File | null>(null);
  const importTextbook = useImportTextbook();
  const navigate = useNavigate();
  const { register, control, handleSubmit, reset, setError, formState: { errors } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { source: "local", grade_level: "7", subject: "General Science" },
  });

  function onSubmit(v: FormValues) {
    const form = new FormData();
    Object.entries(v).forEach(([k, val]) => val != null && form.append(k, String(val)));
    if (file) form.append("file", file);
    importTextbook.mutate(form, {
      onSuccess: (t) => {
        toast.success("Import started", { description: `${t.title} is being processed.` });
        onOpenChange(false);
        reset();
        setFile(null);
        navigate(`/textbooks/${t.id}`);
      },
      onError: (e) => {
        if (e instanceof ApiError) for (const [k, m] of Object.entries(e.fieldErrors)) setError(k as keyof FormValues, { message: m[0] });
        toast.error(errorMessage(e));
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <form onSubmit={handleSubmit(onSubmit)} noValidate>
          <DialogHeader>
            <DialogTitle>Import a textbook</DialogTitle>
            <DialogDescription>The file is split into chapters, lessons and ~150-word chunks, then indexed for search.</DialogDescription>
          </DialogHeader>
          <DialogBody>
            <Field label="Title" htmlFor="tb-title" error={errors.title?.message}>
              <Input id="tb-title" placeholder="e.g. General Science, Class 7" aria-invalid={!!errors.title} {...register("title")} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Subject" htmlFor="tb-subject" error={errors.subject?.message} className="sm:col-span-1">
                <Input id="tb-subject" {...register("subject")} />
              </Field>
              <Field label="Grade" htmlFor="tb-grade">
                <Controller
                  control={control}
                  name="grade_level"
                  render={({ field }) => (
                    <Select id="tb-grade" value={field.value} onValueChange={field.onChange} options={Array.from({ length: 7 }, (_, i) => ({ value: String(i + 6), label: `Grade ${i + 6}` }))} />
                  )}
                />
              </Field>
              <Field label="Source" htmlFor="tb-source">
                <Controller
                  control={control}
                  name="source"
                  render={({ field }) => (
                    <Select
                      id="tb-source"
                      value={field.value}
                      onValueChange={field.onChange}
                      options={[
                        { value: "local", label: "Local textbook" },
                        { value: "TQA", label: "TQA" },
                        { value: "OpenBookQA", label: "OpenBookQA" },
                        { value: "SciQ", label: "SciQ" },
                      ]}
                    />
                  )}
                />
              </Field>
            </div>
            <Field label="Licence note" htmlFor="tb-licence" hint="Record who owns the text and whether you may redistribute excerpts.">
              <Input id="tb-licence" placeholder="e.g. National board textbook · permission pending" {...register("license_note")} />
            </Field>
            <Dropzone file={file} onFile={setFile} />
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={importTextbook.isPending}>
              Start import
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function StatusCell({ t }: { t: Textbook }) {
  const { data: job } = useIngestionJob(t.status === "processing" ? t.ingestion_job_id : null);
  if (t.status === "processing" && job) {
    return (
      <div className="grid w-32 gap-1.5">
        <TextbookStatusBadge status={t.status} />
        <Progress value={job.progress} tone="blue" label="Import progress" />
      </div>
    );
  }
  return <TextbookStatusBadge status={t.status} />;
}

export default function TextbooksPage() {
  usePageMeta([{ label: "Textbooks" }]);
  const { data, isLoading } = useTextbooks();
  const [open, setOpen] = React.useState(false);
  const navigate = useNavigate();

  return (
    <PageContainer>
      <PageHeader
        title="Textbooks"
        description="The curriculum the tutor answers from. Each textbook is split into chapters, lessons and searchable chunks."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Plus />
            Import textbook
          </Button>
        }
      />
      <div className="mt-6">
        {isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : !data?.length ? (
          <EmptyState icon={BookOpen} title="No textbooks yet" description="Import a textbook to start answering questions." action={<Button onClick={() => setOpen(true)}>Import textbook</Button>} />
        ) : (
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="w-full">Textbook</TH>
                  <TH>Source</TH>
                  <TH>Status</TH>
                  <TH className="text-right">Chapters</TH>
                  <TH className="text-right">Lessons</TH>
                  <TH className="text-right">Chunks</TH>
                  <TH className="text-right">Added</TH>
                </TR>
              </THead>
              <TBody>
                {data.map((t) => (
                  <TR key={t.id} interactive tabIndex={0} onClick={() => navigate(`/textbooks/${t.id}`)} onKeyDown={(e) => e.key === "Enter" && navigate(`/textbooks/${t.id}`)}>
                    <TD>
                      <div className="flex items-center gap-3">
                        <div className="flex size-8 shrink-0 items-center justify-center rounded-md border border-border bg-surface">
                          <BookOpen className="size-4 text-muted-foreground" />
                        </div>
                        <div className="min-w-0">
                          <p className="truncate font-medium">{t.title}</p>
                          <p className="truncate text-xs text-muted-foreground">
                            {t.subject}
                            {t.grade_level ? ` · Grade ${t.grade_level}` : ""}
                          </p>
                        </div>
                      </div>
                    </TD>
                    <TD>
                      <Badge tone="outline">{t.source}</Badge>
                    </TD>
                    <TD>
                      <StatusCell t={t} />
                    </TD>
                    <TD className="tabular text-right">{t.chapter_count}</TD>
                    <TD className="tabular text-right">{t.lesson_count}</TD>
                    <TD className="tabular text-right">{formatNumber(t.chunk_count)}</TD>
                    <TD className="whitespace-nowrap text-right text-muted-foreground">{timeAgo(t.created_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
        )}
      </div>
      <ImportDialog open={open} onOpenChange={setOpen} />
    </PageContainer>
  );
}
