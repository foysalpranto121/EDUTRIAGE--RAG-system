import * as React from "react";
import { useParams } from "react-router";
import { Check, Search } from "lucide-react";
import { useDataset, useDatasetItems } from "@/api/queries";
import type { DatasetItem } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { SLICE_META, SliceBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/form-controls";
import { Input } from "@/components/ui/input";
import { EmptyState, KeyValue, PageHeader, Skeleton, Stat } from "@/components/ui/misc";
import { Pagination, Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useDebounced } from "@/lib/hooks";
import { cn, formatNumber } from "@/lib/utils";

type Filter = "all" | "answerable" | "unanswerable" | "false_premise";

function ItemSheet({ item, onClose }: { item: DatasetItem | null; onClose: () => void }) {
  return (
    <Sheet open={!!item} onOpenChange={(v) => !v && onClose()}>
      <SheetContent className="max-w-lg">
        {item && (
          <>
            <SheetHeader>
              <SheetTitle className="text-base">{item.question}</SheetTitle>
              <SheetDescription className="font-mono text-xs">{item.external_id}</SheetDescription>
            </SheetHeader>
            <div className="scrollbar-thin grid flex-1 content-start gap-5 overflow-y-auto p-5">
              {item.options.length > 0 && (
                <div className="grid gap-1.5">
                  <p className="text-xs font-medium text-muted-foreground">Options (hidden from systems at question time)</p>
                  <ul className="grid gap-1.5">
                    {item.options.map((o, i) => (
                      <li
                        key={o}
                        className={cn(
                          "flex items-center gap-2 rounded-md border px-3 py-2 text-[13px]",
                          i === item.gold_option ? "border-green-border bg-green-bg" : "border-border",
                        )}
                      >
                        <span className="font-mono text-xs text-muted-foreground">{String.fromCharCode(65 + i)}</span>
                        <span className="flex-1">{o}</span>
                        {i === item.gold_option && <Check className="size-4 text-green" />}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <KeyValue
                items={[
                  { label: "Gold answer", value: item.gold_answer },
                  { label: "Lesson", value: item.lesson_title ?? "—" },
                  { label: "Learner scope", value: item.scope_max_chapter ? `Up to chapter ${item.scope_max_chapter}` : "—" },
                  { label: "Answerable", value: item.is_answerable ? "Yes" : "No (should be deferred)" },
                  { label: "False premise", value: item.false_premise_statement ?? "None" },
                ]}
              />
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

export default function DatasetDetailPage() {
  const { id } = useParams();
  const datasetId = Number(id);
  const { data: ds } = useDataset(datasetId);
  const [page, setPage] = React.useState(1);
  const [filter, setFilter] = React.useState<Filter>("all");
  const [search, setSearch] = React.useState("");
  const [item, setItem] = React.useState<DatasetItem | null>(null);
  const q = useDebounced(search);
  React.useEffect(() => setPage(1), [filter, q]);
  const { data, isLoading, isFetching } = useDatasetItems(datasetId, { page, filter, search: q });
  usePageMeta([{ label: "Datasets", to: "/research/datasets" }, { label: ds?.name ?? "Dataset" }]);

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={
          ds && (
            <div className="flex items-center gap-2">
              {ds.split === "test" && <SliceBadge slice={ds.slice} withLabel />}
              <Badge tone={ds.split === "test" ? "blue" : "gray"}>{ds.split}</Badge>
            </div>
          )
        }
        title={ds?.name ?? <Skeleton className="h-7 w-72" />}
        description={ds ? `${ds.description} ${ds.split === "test" ? SLICE_META[ds.slice].description + "." : ""}` : undefined}
      />
      {ds && (
        <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label="Items" value={formatNumber(ds.item_count)} />
          <Stat label="Source" value={<span className="text-base">{ds.source}</span>} />
          <Stat label="Corpus version" value={<span className="text-base">{ds.corpus_version}</span>} />
          <Stat label="Licence" value={<span className="text-base">{ds.license_note}</span>} />
        </div>
      )}
      <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search questions or IDs" className="pl-9" aria-label="Search items" />
        </div>
        <Segmented<Filter>
          value={filter}
          onChange={setFilter}
          options={[
            { value: "all", label: "All" },
            { value: "answerable", label: "Answerable" },
            { value: "unanswerable", label: "Unanswerable" },
            { value: "false_premise", label: "False premise" },
          ]}
        />
      </div>
      <div className="mt-4">
        {isLoading ? (
          <Skeleton className="h-96 w-full" />
        ) : !data?.results.length ? (
          <EmptyState title="No items match" description="Try a different filter." />
        ) : (
          <div className={isFetching ? "opacity-70 transition-opacity" : ""}>
            <TableContainer>
              <Table>
                <THead>
                  <TR>
                    <TH>ID</TH>
                    <TH className="w-full">Question</TH>
                    <TH>Gold answer</TH>
                    <TH>Lesson</TH>
                    <TH>Flags</TH>
                  </TR>
                </THead>
                <TBody>
                  {data.results.map((it) => (
                    <TR key={it.id} interactive tabIndex={0} onClick={() => setItem(it)} onKeyDown={(e) => e.key === "Enter" && setItem(it)}>
                      <TD className="whitespace-nowrap font-mono text-xs text-muted-foreground">{it.external_id}</TD>
                      <TD className="max-w-0">
                        <span className="block truncate">{it.question}</span>
                      </TD>
                      <TD className="max-w-56 truncate text-muted-foreground">{it.gold_answer}</TD>
                      <TD className="whitespace-nowrap text-muted-foreground">{it.lesson_title}</TD>
                      <TD>
                        <div className="flex gap-1">
                          {!it.is_answerable && <Badge tone="amber">Unanswerable</Badge>}
                          {it.has_false_premise && <Badge tone="blue">False premise</Badge>}
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </TableContainer>
            <Pagination className="mt-3" page={page} pageSize={20} count={data.count} onPageChange={setPage} />
          </div>
        )}
      </div>
      <ItemSheet item={item} onClose={() => setItem(null)} />
    </PageContainer>
  );
}
