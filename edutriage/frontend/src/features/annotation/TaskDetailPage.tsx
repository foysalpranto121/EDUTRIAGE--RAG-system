import * as React from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { Activity, Download, PenLine, Users } from "lucide-react";
import { downloadFile, errorMessage } from "@/api/client";
import { useAgreement, useAnnotationTask } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { hasRole, useAuth } from "@/app/auth";
import { PageContainer } from "@/app/layout";
import { BarList, ChartCard } from "@/components/domain/charts";
import { Button } from "@/components/ui/button";
import { SimpleMarkdown } from "@/components/ui/markdown";
import { PageHeader, Progress, Skeleton, Stat } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatNumber } from "@/lib/utils";
import { BlindBadge, TaskTypeBadge } from "./shared";
import DatasetReviewPanel from "./DatasetReviewPanel";
import { DownloadComparisonButton, ImportReviewsDialog } from "./ReviewFiles";

export default function TaskDetailPage() {
  const { taskId } = useParams();
  const id = Number(taskId);
  const { data: task, isLoading } = useAnnotationTask(id);
  const { data: agreement } = useAgreement(id);
  const { user } = useAuth();
  const [exporting, setExporting] = React.useState(false);
  usePageMeta([{ label: "Annotation tasks", to: "/research/annotation" }, { label: task?.title ?? "Task" }]);

  if (isLoading || !task) {
    return (
      <PageContainer wide>
        <Skeleton className="h-8 w-72" />
        <Skeleton className="mt-6 h-72 w-full" />
      </PageContainer>
    );
  }

  const done = task.annotators.reduce((a, x) => a + x.done, 0);
  const target = task.annotators.reduce((a, x) => a + x.target, 0);

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={
          <div className="flex items-center gap-2">
            <TaskTypeBadge type={task.type} />
            {task.blind && <BlindBadge />}
          </div>
        }
        title={task.title}
        description={task.description}
        actions={
          <>
            {hasRole(user, ["researcher"]) && (
              <>
                <Button asChild>
                  <Link to={`/research/annotation/${task.id}/progress`}>
                    <Activity />
                    Live progress
                  </Link>
                </Button>
                <ImportReviewsDialog task={task} />
                <DownloadComparisonButton taskId={task.id} />
              </>
            )}
            <Button variant="secondary" asChild>
              <Link to={`/annotate/${task.id}`}>
                <PenLine />
                Open workspace
              </Link>
            </Button>
            <Button
              variant="secondary"
              loading={exporting}
              onClick={async () => {
                setExporting(true);
                try {
                  await downloadFile(`annotation-tasks/${task.id}/export/`, `${task.title.replace(/[^a-z0-9]+/gi, "_")}.csv`);
                } catch (e) {
                  toast.error(errorMessage(e));
                } finally {
                  setExporting(false);
                }
              }}
            >
              <Download />
              Export labels
            </Button>
          </>
        }
      />

      <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Items" value={formatNumber(task.item_count)} />
        <Stat label="Labels collected" value={formatNumber(done)} hint={`of ${formatNumber(target)} assigned`} />
        <Stat label="Annotators" value={task.annotators.length} icon={Users} />
        <Stat
          label={agreement?.metric === "krippendorff_alpha" ? "Krippendorff's α" : "Cohen's κ"}
          value={typeof agreement?.value === "number" ? agreement.value.toFixed(2) : "—"}
          hint={agreement ? `${agreement.interpretation} · ${agreement.overlap_items} overlapping items` : "Computing…"}
          tone={typeof agreement?.value === "number" ? (agreement.value >= 0.6 ? "good" : "bad") : "default"}
        />
      </div>

      {task.type === "dataset_review" && hasRole(user, ["researcher"]) && <DatasetReviewPanel task={task} currentUserId={user?.id} />}

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <section>
          <h2 className="mb-3 text-[15px] font-semibold">Annotator progress</h2>
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="w-full">Annotator</TH>
                  <TH className="min-w-40">Progress</TH>
                  <TH className="text-right">Labels</TH>
                </TR>
              </THead>
              <TBody>
                {task.annotators.map((a) => (
                  <TR key={a.name}>
                    <TD className="font-medium">{a.name}</TD>
                    <TD>
                      <Progress value={(a.done / Math.max(1, a.target)) * 100} tone={a.done >= a.target ? "green" : "default"} label={`${a.name} progress`} />
                    </TD>
                    <TD className="tabular whitespace-nowrap text-right text-muted-foreground">
                      {formatNumber(a.done)} / {formatNumber(a.target)}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
        </section>
        <ChartCard title="Label distribution" description="Across all annotators so far.">
          {agreement ? <BarList items={agreement.label_distribution} color="var(--chart-2)" /> : <Skeleton className="h-40" />}
        </ChartCard>
      </div>

      <section className="mt-6 rounded-lg border border-border bg-background p-5 shadow-sm">
        <h2 className="mb-3 text-[15px] font-semibold">Guidelines</h2>
        <SimpleMarkdown source={task.guidelines} />
      </section>
    </PageContainer>
  );
}
