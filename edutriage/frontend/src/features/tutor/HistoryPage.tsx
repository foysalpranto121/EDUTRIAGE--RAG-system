import * as React from "react";
import { useNavigate } from "react-router";
import { History, Search } from "lucide-react";
import { useHistory } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { OutcomeBadge, RunStatusBadge } from "@/components/domain/status";
import { Segmented } from "@/components/ui/form-controls";
import { Input } from "@/components/ui/input";
import { EmptyState, PageHeader, Skeleton } from "@/components/ui/misc";
import { Pagination, Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useDebounced } from "@/lib/hooks";
import { formatMs, timeAgo } from "@/lib/utils";

type Filter = "all" | "answered" | "premise_corrected" | "deferred";

export default function HistoryPage() {
  usePageMeta([{ label: "History" }]);
  const navigate = useNavigate();
  const [page, setPage] = React.useState(1);
  const [outcome, setOutcome] = React.useState<Filter>("all");
  const [search, setSearch] = React.useState("");
  const q = useDebounced(search);
  React.useEffect(() => setPage(1), [outcome, q]);
  const { data, isLoading, isFetching } = useHistory({ page, outcome, search: q });

  return (
    <PageContainer>
      <PageHeader title="History" description="Every question you've asked, with how the tutor handled it." />
      <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search questions" className="pl-9" aria-label="Search questions" />
        </div>
        <Segmented<Filter>
          value={outcome}
          onChange={setOutcome}
          options={[
            { value: "all", label: "All" },
            { value: "answered", label: "Answered" },
            { value: "premise_corrected", label: "Misconceptions" },
            { value: "deferred", label: "Deferred" },
          ]}
        />
      </div>
      <div className="mt-4">
        {isLoading ? (
          <Skeleton className="h-72 w-full" />
        ) : !data?.results.length ? (
          <EmptyState
            icon={History}
            title={search || outcome !== "all" ? "No questions match" : "No questions yet"}
            description={search || outcome !== "all" ? "Try a different search or filter." : "Ask your first question from the Ask page."}
          />
        ) : (
          <div className={isFetching ? "opacity-70 transition-opacity" : ""}>
            <TableContainer>
              <Table>
                <THead>
                  <TR>
                    <TH className="w-full">Question</TH>
                    <TH>Textbook</TH>
                    <TH>Result</TH>
                    <TH className="text-right">Time</TH>
                    <TH className="text-right">Asked</TH>
                  </TR>
                </THead>
                <TBody>
                  {data.results.map((h) => (
                    <TR
                      key={h.question_id}
                      interactive
                      tabIndex={0}
                      onClick={() => navigate(`/ask/${h.conversation_id}`)}
                      onKeyDown={(e) => e.key === "Enter" && navigate(`/ask/${h.conversation_id}`)}
                    >
                      <TD className="max-w-0">
                        <span className="block truncate font-medium">{h.text}</span>
                      </TD>
                      <TD className="whitespace-nowrap text-muted-foreground">{h.textbook_title}</TD>
                      <TD>{h.outcome ? <OutcomeBadge outcome={h.outcome} /> : <RunStatusBadge status={h.status} />}</TD>
                      <TD className="tabular whitespace-nowrap text-right text-muted-foreground">{formatMs(h.latency_ms)}</TD>
                      <TD className="whitespace-nowrap text-right text-muted-foreground">{timeAgo(h.created_at)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </TableContainer>
            <Pagination className="mt-3" page={page} pageSize={15} count={data.count} onPageChange={setPage} />
          </div>
        )}
      </div>
    </PageContainer>
  );
}
