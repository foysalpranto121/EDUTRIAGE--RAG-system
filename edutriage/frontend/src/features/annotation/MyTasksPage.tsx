import { Link } from "react-router";
import { ArrowRight, CheckCircle2, ClipboardCheck } from "lucide-react";
import { useAnnotationTasks } from "@/api/queries";
import type { AnnotationTask } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { formatNumber, timeAgo } from "@/lib/utils";
import { DownloadMyReviewsButton } from "./ReviewFiles";
import { BlindBadge, TaskTypeBadge } from "./shared";

function TaskCard({ t }: { t: AnnotationTask }) {
  const done = t.my_done >= t.my_target;
  const pct = (t.my_done / Math.max(1, t.my_target)) * 100;
  return (
    <div className="flex flex-col rounded-lg border border-border bg-background p-5 shadow-sm">
      <div className="flex flex-wrap items-center gap-2">
        <TaskTypeBadge type={t.type} />
        {t.blind && <BlindBadge />}
      </div>
      <h3 className="mt-3 text-[15px] font-semibold tracking-tight">{t.title}</h3>
      <p className="mt-1 line-clamp-2 flex-1 text-[13px] text-muted-foreground">{t.description}</p>
      <div className="mt-5 grid gap-2">
        <div className="flex items-center justify-between text-xs">
          <span className="text-muted-foreground">Your progress</span>
          <span className="tabular font-medium">
            {formatNumber(t.my_done)} / {formatNumber(t.my_target)}
          </span>
        </div>
        <Progress value={pct} tone={done ? "green" : "default"} label="Your progress" />
      </div>
      <div className="mt-5 flex items-center justify-between">
        <span className="text-xs text-faint">Created {timeAgo(t.created_at)}</span>
        {done ? (
          <span className="inline-flex items-center gap-1.5 text-[13px] font-medium text-green">
            <CheckCircle2 className="size-4" />
            Done
          </span>
        ) : (
          <Button size="sm" asChild>
            <Link to={`/annotate/${t.id}`}>
              {t.my_done ? "Continue" : "Start"}
              <ArrowRight />
            </Link>
          </Button>
        )}
      </div>
      {t.my_done > 0 && <DownloadMyReviewsButton taskId={t.id} size="sm" className="mt-3 w-full" />}
    </div>
  );
}

export default function MyTasksPage() {
  usePageMeta([{ label: "My tasks" }]);
  const { data, isLoading } = useAnnotationTasks("mine");
  const active = (data ?? []).filter((t) => t.my_done < t.my_target && t.status === "active");
  const finished = (data ?? []).filter((t) => t.my_done >= t.my_target || t.status === "completed");

  return (
    <PageContainer>
      <PageHeader title="Annotation tasks" description="Label items for the EduRel benchmark and the human evaluation. Keyboard shortcuts make each item a few seconds." />
      {isLoading ? (
        <div className="mt-6 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-56" />
          ))}
        </div>
      ) : !data?.length ? (
        <EmptyState className="mt-6" icon={ClipboardCheck} title="No tasks assigned" description="A researcher will assign annotation tasks to you." />
      ) : (
        <>
          <section className="mt-6">
            <h2 className="mb-3 text-sm font-semibold">In progress</h2>
            {active.length ? (
              <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                {active.map((t) => (
                  <TaskCard key={t.id} t={t} />
                ))}
              </div>
            ) : (
              <p className="text-[13px] text-muted-foreground">Nothing left to label. Nice work.</p>
            )}
          </section>
          {finished.length > 0 && (
            <section className="mt-10">
              <h2 className="mb-3 text-sm font-semibold">Finished</h2>
              <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                {finished.map((t) => (
                  <TaskCard key={t.id} t={t} />
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </PageContainer>
  );
}
