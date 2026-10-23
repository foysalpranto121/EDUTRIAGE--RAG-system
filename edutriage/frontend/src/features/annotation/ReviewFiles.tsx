import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckCircle2, FileDown, FileSpreadsheet, FileUp } from "lucide-react";
import { ApiError, api, downloadFile, errorMessage } from "@/api/client";
import type { AnnotationTask, ReviewImportSummary } from "@/api/types";
import { Button, type ButtonProps } from "@/components/ui/button";
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Callout, Spinner } from "@/components/ui/misc";
import { formatDateTime, formatNumber, pluralize } from "@/lib/utils";

function useDownload(path: string, done?: string) {
  const [busy, setBusy] = React.useState(false);
  async function run() {
    setBusy(true);
    try {
      await downloadFile(path);
      if (done) toast.success(done);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, run };
}

/** A reviewer's own reviews of a task, as the colour-coded workbook they send to the researcher. */
export function DownloadMyReviewsButton({ taskId, ...props }: { taskId: number } & Pick<ButtonProps, "size" | "variant" | "className">) {
  const download = useDownload(
    `annotation-tasks/${taskId}/my-reviews-file/`,
    "Your reviews are downloaded. Send that .xlsx file to the researcher as it is.",
  );
  return (
    <Button variant="secondary" {...props} loading={download.busy} onClick={download.run}>
      <FileDown />
      Download my reviews
    </Button>
  );
}

/** Every reviewer's labels side by side, for the researcher. */
export function DownloadComparisonButton({ taskId }: { taskId: number }) {
  const download = useDownload(`annotation-tasks/${taskId}/comparison-file/`);
  return (
    <Button variant="secondary" loading={download.busy} onClick={download.run}>
      <FileSpreadsheet />
      Comparison (.xlsx)
    </Button>
  );
}

function fileErrors(error: unknown): string[] {
  if (error instanceof ApiError && error.fieldErrors.file?.length) return error.fieldErrors.file;
  return [errorMessage(error)];
}

/** Check a reviewer's workbook, then add all of its reviews (or none). */
export function ImportReviewsDialog({ task }: { task: AnnotationTask }) {
  const qc = useQueryClient();
  const input = React.useRef<HTMLInputElement>(null);
  const [file, setFile] = React.useState<File | null>(null);
  const [check, setCheck] = React.useState<ReviewImportSummary | null>(null);
  const [errors, setErrors] = React.useState<string[]>([]);
  const [busy, setBusy] = React.useState<"check" | "import" | null>(null);
  const [imported, setImported] = React.useState<ReviewImportSummary[]>([]);

  function send(chosen: File, dryRun: boolean) {
    const body = new FormData();
    body.append("file", chosen);
    body.append("dry_run", dryRun ? "true" : "false");
    return api.post<ReviewImportSummary>(`annotation-tasks/${task.id}/import-reviews/`, body);
  }

  function clear() {
    setFile(null);
    setCheck(null);
    setErrors([]);
    if (input.current) input.current.value = "";
  }

  async function choose(chosen: File | undefined) {
    setCheck(null);
    setErrors([]);
    setFile(chosen ?? null);
    if (!chosen) return;
    setBusy("check");
    try {
      setCheck(await send(chosen, true));
    } catch (e) {
      setErrors(fileErrors(e));
    } finally {
      setBusy(null);
    }
  }

  async function confirm() {
    if (!file) return;
    setBusy("import");
    try {
      const result = await send(file, false);
      setImported((rows) => [...rows, result]);
      toast.success(`Imported ${formatNumber(result.added)} reviews by ${result.annotator_name}.`);
      clear();
      qc.invalidateQueries({ queryKey: ["annotation-tasks"] });
      qc.invalidateQueries({ queryKey: ["dataset-review-status", task.id] });
      qc.invalidateQueries({ queryKey: ["dataset-item-reviews"] });
    } catch (e) {
      setErrors(fileErrors(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Dialog onOpenChange={(open) => !open && clear()}>
      <DialogTrigger asChild>
        <Button variant="secondary">
          <FileUp />
          Import reviewer file
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Import a reviewer's file</DialogTitle>
          <DialogDescription>
            Choose the .xlsx file a reviewer sent you. Every review is checked against this database first, then all of them are
            added or none. Importing the same file again adds nothing twice.
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          {imported.map((row, index) => (
            <Callout key={index} tone="green" icon={CheckCircle2} title={`${row.annotator_name}: ${formatNumber(row.added)} reviews added`}>
              {formatNumber(row.already_present)} were already here · exported {formatDateTime(row.exported_at)}
            </Callout>
          ))}
          <Input
            ref={input}
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            aria-label="Reviewer file"
            disabled={busy !== null}
            onChange={(event) => choose(event.target.files?.[0])}
          />
          {busy === "check" && (
            <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <Spinner className="size-4" />
              Checking every review in the file…
            </p>
          )}
          {check && check.added > 0 && (
            <Callout tone="blue" title={`Ready to import ${formatNumber(check.added)} reviews by ${check.annotator_name}`}>
              <p>{check.annotator} · exported {formatDateTime(check.exported_at)}</p>
              <p className="mt-1">
                {formatNumber(check.in_file)} reviews in the file: {formatNumber(check.added)} new, {formatNumber(check.already_present)} already
                imported.
              </p>
            </Callout>
          )}
          {check && check.added === 0 && (
            <Callout title="Nothing new in this file">
              All {formatNumber(check.in_file)} reviews by {check.annotator_name} are already imported.
            </Callout>
          )}
          {errors.length > 0 && (
            <Callout tone="red" title="This file cannot be imported. Nothing was added.">
              <ul className="mt-1 list-disc space-y-1 pl-4">
                {errors.map((message, index) => (
                  <li key={index}>{message}</li>
                ))}
              </ul>
            </Callout>
          )}
        </DialogBody>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="secondary">Close</Button>
          </DialogClose>
          <Button onClick={confirm} loading={busy === "import"} disabled={!check || check.added === 0 || busy !== null}>
            {check ? `Import ${pluralize(check.added, "review")}` : "Import reviews"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
