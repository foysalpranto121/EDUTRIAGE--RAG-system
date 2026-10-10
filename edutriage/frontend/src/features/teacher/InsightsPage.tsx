import { CheckCircle2, Lightbulb, MessagesSquare, UserRoundCheck } from "lucide-react";
import { useInsights } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { BarList, ChartCard, StackedAreaChart } from "@/components/domain/charts";
import { PageHeader, Skeleton, Stat } from "@/components/ui/misc";
import { formatNumber, formatPercent } from "@/lib/utils";

const dayLabel = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });

export default function InsightsPage() {
  usePageMeta([{ label: "Insights" }]);
  const { data, isLoading } = useInsights();

  return (
    <PageContainer>
      <PageHeader title="Insights" description="What your students asked over the last 14 days, and where the textbook left gaps." />
      {isLoading || !data ? (
        <div className="mt-6 grid gap-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-72 w-full" />
        </div>
      ) : (
        <>
          <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Questions" value={formatNumber(data.totals.questions)} icon={MessagesSquare} hint="Last 14 days" />
            <Stat label="Answered from the textbook" value={formatPercent(data.totals.answered / data.totals.questions, 0)} icon={CheckCircle2} hint={`${formatNumber(data.totals.answered)} questions`} />
            <Stat label="Misconceptions corrected" value={formatNumber(data.totals.premise_corrected)} icon={Lightbulb} />
            <Stat label="Deferred to teachers" value={formatNumber(data.totals.deferred)} icon={UserRoundCheck} />
          </div>
          <ChartCard className="mt-4" title="Questions per day" description="How the tutor handled each question.">
            <StackedAreaChart
              data={data.outcomes_by_day}
              xKey="date"
              xFormatter={dayLabel}
              series={[
                { key: "answered", name: "Answered", color: "var(--chart-3)" },
                { key: "premise_corrected", name: "Misconception corrected", color: "var(--chart-1)" },
                { key: "deferred", name: "Deferred", color: "var(--chart-4)" },
              ]}
            />
          </ChartCard>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <ChartCard title="Most common misconceptions" description="False premises the tutor corrected. Worth revisiting in class.">
              <BarList items={data.misconceptions} color="var(--chart-1)" />
            </ChartCard>
            <ChartCard title="Topics outside the textbook" description="Questions the tutor deferred. Candidates for extra material.">
              <BarList items={data.deferred_topics} color="var(--chart-4)" />
            </ChartCard>
          </div>
        </>
      )}
    </PageContainer>
  );
}
