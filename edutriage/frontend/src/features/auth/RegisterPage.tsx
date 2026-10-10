import * as React from "react";
import { Link, useNavigate } from "react-router";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ApiError, errorMessage } from "@/api/client";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/form-controls";
import { Field, Input } from "@/components/ui/input";
import { Callout } from "@/components/ui/misc";
import { AuthLayout } from "./AuthLayout";

const schema = z.object({
  display_name: z.string().trim().min(1, "Enter your name.").max(80),
  email: z.string().trim().min(1, "Enter your email.").email("Enter a valid email address."),
  password: z.string().min(8, "Use at least 8 characters."),
  grade_level: z.string().optional(),
  institution: z.string().trim().max(120).optional(),
});
type FormValues = z.infer<typeof schema>;

const GRADES = [
  { value: "none", label: "Not in school" },
  ...Array.from({ length: 7 }, (_, i) => ({ value: String(i + 6), label: `Grade ${i + 6}` })),
];

export default function RegisterPage() {
  const { register: registerUser } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = React.useState<string | null>(null);
  const {
    register,
    control,
    handleSubmit,
    setError: setFieldError,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { grade_level: "7" } });

  async function onSubmit(v: FormValues) {
    setError(null);
    try {
      await registerUser({
        display_name: v.display_name,
        email: v.email,
        password: v.password,
        grade_level: v.grade_level && v.grade_level !== "none" ? Number(v.grade_level) : null,
        institution: v.institution || null,
      });
      navigate("/ask", { replace: true });
    } catch (e) {
      if (e instanceof ApiError && Object.keys(e.fieldErrors).length) {
        for (const [k, msgs] of Object.entries(e.fieldErrors)) setFieldError(k as keyof FormValues, { message: msgs[0] });
      }
      setError(errorMessage(e));
    }
  }

  return (
    <AuthLayout
      title="Create a student account"
      subtitle="Teachers and researchers get access from an admin."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-foreground underline-offset-4 hover:underline">
            Log in
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit(onSubmit)} className="grid gap-4" noValidate>
        {error && <Callout tone="red" title={error} />}
        <Field label="Name" htmlFor="display_name" error={errors.display_name?.message}>
          <Input id="display_name" autoComplete="name" autoFocus aria-invalid={!!errors.display_name} {...register("display_name")} />
        </Field>
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label="Password" htmlFor="password" error={errors.password?.message} hint="At least 8 characters.">
          <Input id="password" type="password" autoComplete="new-password" aria-invalid={!!errors.password} {...register("password")} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Grade" htmlFor="grade_level" hint="Used to keep answers at your level.">
            <Controller
              control={control}
              name="grade_level"
              render={({ field }) => <Select id="grade_level" value={field.value} onValueChange={field.onChange} options={GRADES} />}
            />
          </Field>
          <Field label="School (optional)" htmlFor="institution" error={errors.institution?.message}>
            <Input id="institution" autoComplete="organization" {...register("institution")} />
          </Field>
        </div>
        <Button type="submit" size="lg" loading={isSubmitting} className="mt-1 w-full">
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
