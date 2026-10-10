import * as React from "react";
import { useNavigate } from "react-router";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { toast } from "sonner";
import { Cpu, Moon, Timer } from "lucide-react";
import { ApiError, errorMessage } from "@/api/client";
import { useCorpusVersions, useCreateExperiment, useDatasets, useSystems } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { SliceBadge, SystemKindBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox, Select, Switch } from "@/components/ui/form-controls";
import { Field, Input, Label, Textarea } from "@/components/ui/input";
import { Callout, PageHeader, Separator, Skeleton } from "@/components/ui/misc";
import { cn, formatHours, formatNumber, isMockMode } from "@/lib/utils";
import { GENERATORS } from "./shared";

const schema = z.object({
  name: z.string().trim().min(1, "Enter a name."),
  system_key: z.string().min(1, "Choose a system."),
  dataset_ids: z.array(z.number()).min(1, "Choose at least one dataset."),
  corpus_version_id: z.string().min(1, "Choose a corpus version."),
  generator_model: z.string(),
  seed: z.coerce.number().int().min(0).max(99999),
  notes: z.string().max(500).optional(),
  start: z.boolean(),
});
type FormValues = z.input<typeof schema>;
type Parsed = z.output<typeof schema>;

export default function NewExperimentPage() {
  usePageMeta([{ label: "Experiments", to: "/research/experiments" }, { label: "New experiment" }]);
  const navigate = useNavigate();
  const { data: systems } = useSystems();
  const { data: datasets } = useDatasets();
  const { data: corpora } = useCorpusVersions();
  const create = useCreateExperiment();

  const { register, control, handleSubmit, watch, setValue, setError, formState: { errors } } = useForm<FormValues, unknown, Parsed>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", system_key: "edutriage", dataset_ids: [], corpus_version_id: "", generator_model: GENERATORS[0].value, seed: 13, notes: "", start: true },
  });

  React.useEffect(() => {
    if (corpora?.length && !watch("corpus_version_id")) {
      const ready = corpora.find((c) => c.status === "ready" && c.name.startsWith("TQA full")) ?? corpora.find((c) => c.status === "ready");
      if (ready) setValue("corpus_version_id", String(ready.id));
    }
  }, [corpora, setValue, watch]);

  const systemKey = watch("system_key");
  const datasetIds = watch("dataset_ids");
  const system = systems?.find((s) => s.key === systemKey);
  const items = (datasets ?? []).filter((d) => datasetIds.includes(d.id)).reduce((a, d) => a + d.item_count, 0);
  const hours = system ? (items * system.est_seconds_per_question) / 3600 : 0;

  function onSubmit(v: Parsed) {
    create.mutate(
      { ...v, corpus_version_id: Number(v.corpus_version_id), notes: v.notes ?? "" },
      {
        onSuccess: (e) => {
          toast.success(v.start ? "Experiment started" : "Experiment saved as draft");
          navigate(`/research/experiments/${e.id}`);
        },
        onError: (e) => {
          if (e instanceof ApiError) for (const [k, m] of Object.entries(e.fieldErrors)) setError(k as keyof FormValues, { message: m[0] });
          toast.error(errorMessage(e));
        },
      },
    );
  }

  const groups = ["ours", "baseline", "ablation", "mock"] as const;
  const testSets = (datasets ?? []).filter((d) => d.split === "test");
  const otherSets = (datasets ?? []).filter((d) => d.split !== "test");

  return (
    <PageContainer>
      <PageHeader title="New experiment" description="Run one system over the datasets you choose. Results are saved per item, so a run can be cancelled and resumed." />
      <form onSubmit={handleSubmit(onSubmit)} noValidate className="mt-8 grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="grid gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Basics</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4">
              <Field label="Name" htmlFor="exp-name" error={errors.name?.message}>
                <Input id="exp-name" placeholder="e.g. EduTriage · EduRel test · α 0.10" aria-invalid={!!errors.name} {...register("name")} />
              </Field>
              <Field label="System" htmlFor="exp-system" error={errors.system_key?.message} hint={system?.description}>
                {!systems ? (
                  <Skeleton className="h-9" />
                ) : (
                  <Controller
                    control={control}
                    name="system_key"
                    render={({ field }) => (
                      <Select
                        id="exp-system"
                        value={field.value}
                        onValueChange={field.onChange}
                        options={groups.flatMap((g) =>
                          systems
                            .filter((s) => s.kind === g && s.is_active)
                            .map((s) => ({ value: s.key, label: `${s.key === s.name ? s.name : `${s.key} · ${s.name}`}` })),
                        )}
                      />
                    )}
                  />
                )}
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Generator model" htmlFor="exp-gen">
                  <Controller control={control} name="generator_model" render={({ field }) => <Select id="exp-gen" value={field.value} onValueChange={field.onChange} options={GENERATORS} />} />
                </Field>
                <Field label="Corpus version" htmlFor="exp-corpus" error={errors.corpus_version_id?.message}>
                  <Controller
                    control={control}
                    name="corpus_version_id"
                    render={({ field }) => (
                      <Select
                        id="exp-corpus"
                        value={field.value || undefined}
                        onValueChange={field.onChange}
                        options={(corpora ?? []).map((c) => ({ value: String(c.id), label: c.name, disabled: c.status !== "ready", description: c.status !== "ready" ? "Index not built" : undefined }))}
                      />
                    )}
                  />
                </Field>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Datasets</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4">
              <Controller
                control={control}
                name="dataset_ids"
                render={({ field }) => {
                  const toggle = (id: number, on: boolean) => field.onChange(on ? [...field.value, id] : field.value.filter((x) => x !== id));
                  const renderSet = (list: typeof testSets) => (
                    <div className="grid gap-2 sm:grid-cols-2">
                      {list.map((d) => {
                        const on = field.value.includes(d.id);
                        return (
                          <label
                            key={d.id}
                            className={cn("flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors", on ? "border-foreground bg-surface" : "border-border hover:bg-hover")}
                          >
                            <Checkbox checked={on} onCheckedChange={(v) => toggle(d.id, !!v)} className="mt-0.5" />
                            <span className="min-w-0 flex-1">
                              <span className="flex items-center gap-2">
                                <span className="truncate text-[13px] font-medium">{d.name}</span>
                              </span>
                              <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                                <SliceBadge slice={d.slice} />
                                {formatNumber(d.item_count)} items · {d.split}
                              </span>
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  );
                  return (
                    <div className="grid gap-4">
                      <div className="flex items-center justify-between">
                        <Label>Test slices</Label>
                        <Button type="button" variant="link" size="sm" onClick={() => field.onChange(testSets.map((d) => d.id))}>
                          Select all test slices
                        </Button>
                      </div>
                      {renderSet(testSets)}
                      <Separator />
                      <Label>Other splits</Label>
                      {renderSet(otherSets)}
                    </div>
                  );
                }}
              />
              {errors.dataset_ids && <p className="text-xs text-red">{errors.dataset_ids.message}</p>}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Reproducibility</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4">
              <Field label="Seed" htmlFor="exp-seed" error={errors.seed?.message} hint="Decoding is greedy; the seed controls sampling in baselines that sample.">
                <Input id="exp-seed" type="number" className="w-32" {...register("seed")} />
              </Field>
              <Field label="Notes" htmlFor="exp-notes" hint="What this run tests. Shown on the experiment page.">
                <Textarea id="exp-notes" rows={3} {...register("notes")} />
              </Field>
            </CardContent>
          </Card>
        </div>

        <aside className="lg:sticky lg:top-20 lg:self-start">
          <Card>
            <CardHeader>
              <CardTitle>Summary</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 text-[13px]">
              {system && (
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium">{system.name}</span>
                  <SystemKindBadge kind={system.kind} />
                </div>
              )}
              <div className="grid gap-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Items</span>
                  <span className="tabular font-medium">{formatNumber(items)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Timer className="size-3.5" />
                    Est. per question
                  </span>
                  <span className="tabular font-medium">{system ? `~${system.est_seconds_per_question} s` : "—"}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Cpu className="size-3.5" />
                    GPU time (RTX 3050 Ti)
                  </span>
                  <span className="tabular font-medium">{items ? formatHours(hours) : "—"}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Moon className="size-3.5" />
                    Overnight runs (10 h)
                  </span>
                  <span className="tabular font-medium">{items ? Math.max(1, Math.ceil(hours / 10)) : "—"}</span>
                </div>
              </div>
              <Separator />
              <label className="flex items-center justify-between gap-3">
                <span>
                  <span className="block font-medium">Start immediately</span>
                  <span className="block text-xs text-muted-foreground">Otherwise saved as a draft</span>
                </span>
                <Controller control={control} name="start" render={({ field }) => <Switch checked={field.value} onCheckedChange={field.onChange} aria-label="Start immediately" />} />
              </label>
              <Button type="submit" className="w-full" loading={create.isPending}>
                Create experiment
              </Button>
              {isMockMode && (
                <Callout tone="gray" className="text-xs">
                  Mock runs advance at about 3 items per second so you can see progress.
                </Callout>
              )}
            </CardContent>
          </Card>
        </aside>
      </form>
    </PageContainer>
  );
}
