import * as React from "react";
import { useParams } from "react-router";
import { BookText, Check, Loader2 } from "lucide-react";
import { useGlossary, useIngestionJob, useLesson, useTextbookStructure } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { TextbookStatusBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/form-controls";
import { Callout, EmptyState, PageHeader, Progress, Skeleton, Stat } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";

function LessonChunks({ lessonId }: { lessonId: number }) {
  const { data, isLoading } = useLesson(lessonId);
  if (isLoading) return <Skeleton className="h-64 w-full" />;
  if (!data) return null;
  return (
    <div className="grid gap-3">
      <div>
        <p className="text-xs text-muted-foreground">
          Chapter {data.breadcrumb.chapter_number} · {data.breadcrumb.chapter}
        </p>
        <h2 className="mt-0.5 text-lg font-semibold tracking-tight">{data.title}</h2>
      </div>
      {data.chunks.map((c) => (
        <div key={c.id} className="rounded-lg border border-border bg-background p-4 shadow-sm">
          <div className="mb-2 flex items-center gap-2 text-xs text-muted-foreground">
            <span className="font-mono">chunk #{c.id}</span>
            <span>·</span>
            <span>
              {c.order} of {data.chunks.length}
            </span>
            <span className="ml-auto tabular">{c.word_count} words</span>
          </div>
          <p className="text-[14px] leading-7">{c.text}</p>
        </div>
      ))}
    </div>
  );
}

function IngestionLog({ jobId }: { jobId: number }) {
  const { data } = useIngestionJob(jobId);
  if (!data) return <Skeleton className="h-40 w-full" />;
  const running = data.status === "running" || data.status === "queued";
  return (
    <div className="grid max-w-2xl gap-4">
      <div className="flex items-center gap-3">
        <Progress value={data.progress} tone={running ? "blue" : "green"} label="Import progress" />
        <span className="tabular w-10 text-right font-mono text-xs">{data.progress}%</span>
      </div>
      <ol className="grid gap-2 rounded-lg border border-border bg-surface p-4 font-mono text-xs">
        {data.log.map((line, i) => {
          const last = i === data.log.length - 1;
          return (
            <li key={i} className="flex items-center gap-2.5">
              {last && running ? <Loader2 className="size-3.5 animate-spin text-blue" /> : <Check className="size-3.5 text-green" />}
              {line}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export default function TextbookDetailPage() {
  const { id } = useParams();
  const textbookId = Number(id);
  const { data, isLoading } = useTextbookStructure(textbookId);
  const { data: glossary } = useGlossary(textbookId);
  const [lessonId, setLessonId] = React.useState<number | null>(null);
  usePageMeta([{ label: "Textbooks", to: "/textbooks" }, { label: data?.textbook.title ?? "Textbook" }]);

  React.useEffect(() => {
    if (!lessonId && data?.chapters[0]?.lessons[0]) setLessonId(data.chapters[0].lessons[0].id);
  }, [data, lessonId]);

  if (isLoading || !data) {
    return (
      <PageContainer>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="mt-6 h-96 w-full" />
      </PageContainer>
    );
  }
  const t = data.textbook;

  return (
    <PageContainer>
      <PageHeader
        title={t.title}
        description={`${t.subject}${t.grade_level ? ` · Grade ${t.grade_level}` : ""}`}
        eyebrow={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="outline">{t.source}</Badge>
            <TextbookStatusBadge status={t.status} />
          </div>
        }
      />
      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Chapters" value={t.chapter_count} />
        <Stat label="Lessons" value={t.lesson_count} />
        <Stat label="Chunks" value={formatNumber(t.chunk_count)} hint="~150 words each" />
        <Stat label="Glossary terms" value={glossary?.length ?? "—"} />
      </div>
      <Callout tone="gray" className="mt-4" icon={BookText} title="Licence">
        {t.license_note}
      </Callout>

      <Tabs defaultValue={t.status === "processing" ? "log" : "content"} className="mt-8">
        <TabsList>
          <TabsTrigger value="content">Content</TabsTrigger>
          <TabsTrigger value="glossary">Glossary</TabsTrigger>
          {t.ingestion_job_id && <TabsTrigger value="log">Import log</TabsTrigger>}
        </TabsList>
        <TabsContent value="content">
          {data.chapters.length === 0 ? (
            <EmptyState title="No content yet" description="The import is still running." />
          ) : (
            <div className="grid gap-6 md:grid-cols-[260px_1fr]">
              <nav aria-label="Chapters and lessons" className="md:sticky md:top-20 md:self-start">
                <ul className="grid gap-4">
                  {data.chapters.map((c) => (
                    <li key={c.id}>
                      <p className="mb-1 px-2 text-xs font-medium text-muted-foreground">
                        Chapter {c.number} · {c.title}
                      </p>
                      <ul className="grid gap-0.5">
                        {c.lessons.map((l) => (
                          <li key={l.id}>
                            <button
                              type="button"
                              onClick={() => setLessonId(l.id)}
                              aria-current={lessonId === l.id ? "true" : undefined}
                              className={cn(
                                "flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors hover:bg-hover",
                                lessonId === l.id && "bg-subtle font-medium",
                              )}
                            >
                              <span className="truncate">{l.title}</span>
                              <span className="tabular shrink-0 text-xs text-faint">{l.chunk_count}</span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              </nav>
              <div className="min-w-0">{lessonId && <LessonChunks lessonId={lessonId} />}</div>
            </div>
          )}
        </TabsContent>
        <TabsContent value="glossary">
          {!glossary?.length ? (
            <EmptyState title="No glossary terms" description="Glossary terms help the tutor map student wording to textbook vocabulary." />
          ) : (
            <TableContainer>
              <Table>
                <THead>
                  <TR>
                    <TH>Term</TH>
                    <TH className="w-full">Definition</TH>
                    <TH>Lesson</TH>
                  </TR>
                </THead>
                <TBody>
                  {glossary.map((g) => (
                    <TR key={g.id}>
                      <TD className="whitespace-nowrap font-medium">{g.term}</TD>
                      <TD className="text-muted-foreground">{g.definition}</TD>
                      <TD className="whitespace-nowrap text-muted-foreground">{g.lesson_title ?? "—"}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </TableContainer>
          )}
        </TabsContent>
        {t.ingestion_job_id && (
          <TabsContent value="log">
            <IngestionLog jobId={t.ingestion_job_id} />
          </TabsContent>
        )}
      </Tabs>
    </PageContainer>
  );
}
