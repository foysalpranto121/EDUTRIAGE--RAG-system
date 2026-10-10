import * as React from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ArrowRight, ClipboardCheck, Eye, EyeOff, FlaskConical, GraduationCap, School, ShieldCheck } from "lucide-react";
import { errorMessage } from "@/api/client";
import type { Role } from "@/api/types";
import { ROLE_HOME, useAuth } from "@/app/auth";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Callout } from "@/components/ui/misc";
import { isMockMode } from "@/lib/utils";
import { AuthLayout } from "./AuthLayout";

const schema = z.object({
  email: z.string().trim().min(1, "Enter your email.").email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type FormValues = z.infer<typeof schema>;

const DEMO: { role: Role; label: string; description: string; icon: typeof School }[] = [
  { role: "student", label: "Student", description: "Ask questions", icon: GraduationCap },
  { role: "teacher", label: "Teacher", description: "Review questions", icon: School },
  { role: "researcher", label: "Researcher", description: "Run experiments", icon: FlaskConical },
  { role: "annotator", label: "Annotator", description: "Label data", icon: ClipboardCheck },
  { role: "admin", label: "Admin", description: "Full access", icon: ShieldCheck },
];

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [error, setError] = React.useState<string | null>(null);
  const [showPassword, setShowPassword] = React.useState(false);
  const [demoLoading, setDemoLoading] = React.useState<Role | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  async function go(email: string, password: string) {
    setError(null);
    try {
      const user = await login(email, password);
      const next = params.get("next");
      navigate(next && next.startsWith("/") ? next : ROLE_HOME[user.role], { replace: true });
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <AuthLayout
      title="Log in to EduTriage"
      subtitle="Reliable answers from your course textbook."
      footer={
        <>
          Don't have an account?{" "}
          <Link to="/register" className="font-medium text-foreground underline-offset-4 hover:underline">
            Sign up
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit((v) => go(v.email, v.password))} className="grid gap-4" noValidate>
        {error && <Callout tone="red" title={error} />}
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" autoFocus aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label="Password" htmlFor="password" error={errors.password?.message}>
          <div className="relative">
            <Input
              id="password"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              aria-invalid={!!errors.password}
              className="pr-10"
              {...register("password")}
            />
            <button
              type="button"
              onClick={() => setShowPassword((s) => !s)}
              className="absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:text-foreground"
              aria-label={showPassword ? "Hide password" : "Show password"}
            >
              {showPassword ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
            </button>
          </div>
        </Field>
        <Button type="submit" size="lg" loading={isSubmitting} className="mt-1 w-full">
          Log in
          <ArrowRight />
        </Button>
      </form>

      {isMockMode && (
        <div className="mt-8">
          <div className="flex items-center gap-3 text-xs text-faint">
            <span className="h-px flex-1 bg-border" />
            Demo accounts · password demo1234
            <span className="h-px flex-1 bg-border" />
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {DEMO.map((d) => (
              <button
                key={d.role}
                type="button"
                disabled={!!demoLoading}
                onClick={async () => {
                  setDemoLoading(d.role);
                  await go(`${d.role}@edutriage.dev`, "demo1234");
                  setDemoLoading(null);
                }}
                className="group flex flex-col items-start gap-1.5 rounded-lg border border-border bg-background p-3 text-left shadow-sm transition-colors hover:border-border-strong hover:bg-surface disabled:opacity-60"
              >
                <d.icon className="size-4 text-muted-foreground group-hover:text-foreground" />
                <span className="text-[13px] font-medium">{demoLoading === d.role ? "Logging in…" : d.label}</span>
                <span className="text-xs text-muted-foreground">{d.description}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </AuthLayout>
  );
}
