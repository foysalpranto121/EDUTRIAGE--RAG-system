import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  Agreement,
  AnnotationInput,
  AnnotationTask,
  AnnotationTaskType,
  CampaignProgress,
  CompareData,
  Conversation,
  ConversationDetail,
  CorpusVersion,
  Dataset,
  DatasetItem,
  Experiment,
  GateCalibration,
  GlossaryTerm,
  HistoryItem,
  IngestionJob,
  Insights,
  ItemResult,
  LessonDetail,
  Chunk,
  NextItem,
  Paginated,
  PipelineRun,
  ReviewStatus,
  SliceBreakdown,
  SystemConfig,
  SystemHealth,
  TeacherReview,
  Textbook,
  TextbookStructure,
  Trace,
} from "./types";

const FINAL_RUN = new Set(["succeeded", "failed", "cancelled"]);

export const qk = {
  textbooks: ["textbooks"] as const,
  textbook: (id: number) => ["textbooks", id] as const,
  structure: (id: number) => ["textbooks", id, "structure"] as const,
  glossary: (id: number) => ["textbooks", id, "glossary"] as const,
  lesson: (id: number) => ["lessons", id] as const,
  chunk: (id: number) => ["chunks", id] as const,
  ingestion: (id: number) => ["ingestion", id] as const,
  corpus: ["corpus-versions"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: number) => ["conversations", id] as const,
  history: (q: object) => ["history", q] as const,
  run: (id: string) => ["runs", id] as const,
  trace: (id: string) => ["runs", id, "trace"] as const,
  reviews: (status: string) => ["reviews", status] as const,
  insights: ["insights"] as const,
  systems: ["systems"] as const,
  datasets: ["datasets"] as const,
  dataset: (id: number) => ["datasets", id] as const,
  datasetItems: (id: number, q: object) => ["datasets", id, "items", q] as const,
  experiments: (q: object) => ["experiments", q] as const,
  experiment: (id: string) => ["experiment", id] as const,
  results: (id: string, q: object) => ["experiment", id, "results", q] as const,
  breakdown: (id: string) => ["experiment", id, "breakdown"] as const,
  compare: (ids: string[]) => ["compare", ids] as const,
  calibrations: ["calibrations"] as const,
  tasks: (scope: string) => ["annotation-tasks", scope] as const,
  task: (id: number) => ["annotation-tasks", "detail", id] as const,
  nextItem: (id: number) => ["annotation-tasks", id, "next"] as const,
  agreement: (id: number) => ["annotation-tasks", id, "agreement"] as const,
  health: ["system", "health"] as const,
};

/* ---------------- curriculum ---------------- */
export const useTextbooks = () =>
  useQuery({
    queryKey: qk.textbooks,
    queryFn: () => api.get<Textbook[]>("textbooks/"),
    refetchInterval: (q) => (q.state.data?.some((t) => t.status === "processing") ? 1500 : false),
  });

export const useTextbookStructure = (id: number | undefined) =>
  useQuery({
    queryKey: qk.structure(id ?? 0),
    queryFn: () => api.get<TextbookStructure>(`textbooks/${id}/structure/`),
    enabled: !!id,
  });

export const useSuggestedQuestions = (textbookId: number | undefined) =>
  useQuery({
    queryKey: ["textbooks", textbookId ?? 0, "suggestions"],
    queryFn: () => api.get<{ question: string; tag: string }[]>(`textbooks/${textbookId}/suggested-questions/`),
    enabled: !!textbookId,
    staleTime: Infinity,
  });

export const useGlossary = (id: number) =>
  useQuery({ queryKey: qk.glossary(id), queryFn: () => api.get<GlossaryTerm[]>(`textbooks/${id}/glossary/`) });

export const useLesson = (id: number | null) =>
  useQuery({
    queryKey: qk.lesson(id ?? 0),
    queryFn: () => api.get<LessonDetail>(`lessons/${id}/`),
    enabled: !!id,
  });

export const useChunk = (id: number | null) =>
  useQuery({ queryKey: qk.chunk(id ?? 0), queryFn: () => api.get<Chunk>(`chunks/${id}/`), enabled: !!id });

export const useIngestionJob = (id: number | null) =>
  useQuery({
    queryKey: qk.ingestion(id ?? 0),
    queryFn: () => api.get<IngestionJob>(`ingestion-jobs/${id}/`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 1000 : false),
  });

export function useImportTextbook() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (form: FormData) => api.post<Textbook>("textbooks/", form),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.textbooks }),
  });
}

export const useCorpusVersions = () =>
  useQuery({
    queryKey: qk.corpus,
    queryFn: () => api.get<CorpusVersion[]>("corpus-versions/"),
    refetchInterval: (q) => (q.state.data?.some((c) => c.status === "building") ? 1000 : false),
  });

export function useCreateCorpusVersion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; textbook_ids: number[]; held_out_percent: number }) =>
      api.post<CorpusVersion>("corpus-versions/", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.corpus }),
  });
}

export function useBuildIndex() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.post<CorpusVersion>(`corpus-versions/${id}/build-index/`),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.corpus }),
  });
}

/* ---------------- tutor ---------------- */
export const useConversations = () =>
  useQuery({ queryKey: qk.conversations, queryFn: () => api.get<Conversation[]>("conversations/") });

export const useConversation = (id: number) =>
  useQuery({ queryKey: qk.conversation(id), queryFn: () => api.get<ConversationDetail>(`conversations/${id}/`) });

export function useStartConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { textbook_id: number; scope_max_chapter: number; question?: string }) =>
      api.post<ConversationDetail>("conversations/", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.conversations }),
  });
}
export function useAskQuestion(conversationId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) =>
      api.post<PipelineRun>(`conversations/${conversationId}/questions/`, { text }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.conversation(conversationId) });
      qc.invalidateQueries({ queryKey: qk.conversations });
    },
  });
}

export const useRun = (id: string | null | undefined, enabled = true, initialData?: PipelineRun) =>
  useQuery({
    queryKey: qk.run(id ?? ""),
    queryFn: () => api.get<PipelineRun>(`runs/${id}/`),
    enabled: !!id && enabled,
    initialData,
    refetchInterval: (q) => (q.state.data && FINAL_RUN.has(q.state.data.status) ? false : 900),
  });

export const useTrace = (id: string, live: boolean) =>
  useQuery({
    queryKey: qk.trace(id),
    queryFn: () => api.get<Trace>(`runs/${id}/trace/`),
    refetchInterval: live ? 1000 : false,
  });

export function useCancelRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<PipelineRun>(`runs/${id}/cancel/`),
    onSuccess: (run) => qc.setQueryData(qk.run(run.id), run),
  });
}

export function useFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { responseId: number; runId: string; helpful?: boolean; flag_reason?: string }) =>
      api.post(`responses/${v.responseId}/feedback/`, {
        helpful: v.helpful,
        // A flag reason only exists when the answer was flagged.
        flagged: v.flag_reason ? true : undefined,
        flag_reason: v.flag_reason,
      }),
    onSuccess: (_d, v) => qc.invalidateQueries({ queryKey: qk.run(v.runId) }),
  });
}

export function useSendToTeacher() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { responseId: number; runId: string; note?: string }) =>
      api.post(`responses/${v.responseId}/send-to-teacher/`, { student_note: v.note }),
    onSuccess: (_d, v) => qc.invalidateQueries({ queryKey: qk.run(v.runId) }),
  });
}

export const useHistory = (q: { page: number; outcome?: string; search?: string }) =>
  useQuery({
    queryKey: qk.history(q),
    queryFn: () => api.get<Paginated<HistoryItem>>("history/", q),
    placeholderData: keepPreviousData,
  });

/* ---------------- teacher ---------------- */
export const useReviews = (status: ReviewStatus) =>
  useQuery({ queryKey: qk.reviews(status), queryFn: () => api.get<TeacherReview[]>("reviews/", { status }) });

export function useResolveReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; status: "answered" | "dismissed"; teacher_answer?: string }) =>
      api.patch<TeacherReview>(`reviews/${v.id}/`, v),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reviews"] }),
  });
}

export const useInsights = () => useQuery({ queryKey: qk.insights, queryFn: () => api.get<Insights>("insights/") });

/* ---------------- research ---------------- */
export const useSystems = () => useQuery({ queryKey: qk.systems, queryFn: () => api.get<SystemConfig[]>("systems/") });

export function useToggleSystem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; is_active: boolean }) => api.patch<SystemConfig>(`systems/${v.id}/`, v),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.systems }),
  });
}

export const useDatasets = () => useQuery({ queryKey: qk.datasets, queryFn: () => api.get<Dataset[]>("datasets/") });

export const useDataset = (id: number) =>
  useQuery({ queryKey: qk.dataset(id), queryFn: () => api.get<Dataset>(`datasets/${id}/`) });

export const useDatasetItems = (id: number, q: { page: number; search?: string; filter?: string }) =>
  useQuery({
    queryKey: qk.datasetItems(id, q),
    queryFn: () => api.get<Paginated<DatasetItem>>(`datasets/${id}/items/`, q),
    placeholderData: keepPreviousData,
  });

export function useImportDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (form: FormData) => api.post<Dataset>("datasets/import/", form),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.datasets }),
  });
}

export const useExperiments = (q: { status?: string } = {}) =>
  useQuery({
    queryKey: qk.experiments(q),
    queryFn: () => api.get<Experiment[]>("experiments/", q),
    refetchInterval: (query) => (query.state.data?.some((e) => e.status === "running") ? 3000 : false),
  });

export const useExperiment = (id: string) =>
  useQuery({
    queryKey: qk.experiment(id),
    queryFn: () => api.get<Experiment>(`experiments/${id}/`),
    refetchInterval: (q) => (q.state.data && ["running", "queued"].includes(q.state.data.status) ? 2000 : false),
  });

export const useExperimentResults = (
  id: string,
  q: { page: number; slice?: string; outcome?: string; correct?: string; harmful?: string },
) =>
  useQuery({
    queryKey: qk.results(id, q),
    queryFn: () => api.get<Paginated<ItemResult>>(`experiments/${id}/results/`, q),
    placeholderData: keepPreviousData,
  });

export const useExperimentBreakdown = (id: string) =>
  useQuery({ queryKey: qk.breakdown(id), queryFn: () => api.get<SliceBreakdown[]>(`experiments/${id}/breakdown/`) });

export function useCreateExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      system_key: string;
      dataset_ids: number[];
      corpus_version_id: number;
      generator_model: string;
      seed: number;
      notes: string;
      start: boolean;
    }) => api.post<Experiment>("experiments/", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["experiments"] }),
  });
}

export function useExperimentAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; action: "start" | "cancel" | "resume" | "recompute" }) =>
      api.post<Experiment>(
        v.action === "recompute" ? `experiments/${v.id}/metrics/recompute/` : `experiments/${v.id}/${v.action}/`,
      ),
    onSuccess: (exp) => {
      qc.setQueryData(qk.experiment(exp.id), exp);
      qc.invalidateQueries({ queryKey: ["experiments"] });
    },
  });
}

export const useCompare = (ids: string[]) =>
  useQuery({
    queryKey: qk.compare(ids),
    queryFn: () => api.get<CompareData>("experiments/compare/", { ids }),
    enabled: ids.length > 0,
    placeholderData: keepPreviousData,
  });

export const useCalibrations = () =>
  useQuery({ queryKey: qk.calibrations, queryFn: () => api.get<GateCalibration[]>("calibrations/") });

export function usePlayground() {
  return useMutation({
    mutationFn: (body: { question: string; textbook_id: number; scope_max_chapter: number; system_keys: string[] }) =>
      api.post<{ runs: PipelineRun[] }>("playground/", body),
  });
}

/* ---------------- annotation ---------------- */
export const useAnnotationTasks = (scope: "mine" | "all") =>
  useQuery({
    queryKey: qk.tasks(scope),
    queryFn: () => api.get<AnnotationTask[]>("annotation-tasks/", { scope }),
  });

export const useAnnotationTask = (id: number) =>
  useQuery({ queryKey: qk.task(id), queryFn: () => api.get<AnnotationTask>(`annotation-tasks/${id}/`) });

export const useNextItem = (taskId: number) =>
  useQuery({
    queryKey: qk.nextItem(taskId),
    queryFn: () => api.get<NextItem>(`annotation-tasks/${taskId}/next-item/`),
    staleTime: Infinity,
  });

export function useSubmitAnnotation(taskId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { itemId: number; input: AnnotationInput }) =>
      api.post<NextItem>(`annotation-items/${v.itemId}/annotations/`, v.input),
    onSuccess: (next) => {
      qc.setQueryData(qk.nextItem(taskId), next);
      qc.invalidateQueries({ queryKey: ["annotation-tasks", "mine"] });
    },
  });
}

/** A review campaign's live progress; refreshes every 10 s while the page is visible. */
export const useCampaignProgress = (taskId: number, live: boolean) =>
  useQuery({
    queryKey: ["annotation-tasks", taskId, "live-progress"],
    queryFn: () => api.get<CampaignProgress>(`annotation-tasks/${taskId}/live-progress/`),
    refetchInterval: live ? 10_000 : false,
    refetchIntervalInBackground: false,
  });

export const useAgreement = (taskId: number) =>
  useQuery({ queryKey: qk.agreement(taskId), queryFn: () => api.get<Agreement>(`annotation-tasks/${taskId}/agreement/`) });

export function useCreateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { title: string; type: AnnotationTaskType; source_dataset_id: number; blind: boolean; per_annotator: number }) =>
      api.post<AnnotationTask>("annotation-tasks/", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["annotation-tasks"] }),
  });
}

/* ---------------- system ---------------- */
export const useHealth = (enabled = true) =>
  useQuery({
    queryKey: qk.health,
    queryFn: () => api.get<SystemHealth>("system/health/"),
    enabled,
    refetchInterval: enabled ? 5000 : false,
  });
