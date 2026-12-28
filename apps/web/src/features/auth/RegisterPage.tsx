import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/design-system/primitives/button";

import { useAuth } from "./auth-context";
import { AuthLayout } from "./AuthLayout";
import { Field } from "./Field";
import { problemFrom, type FormProblem } from "./form-errors";
import { HOME_AFTER_SIGN_IN } from "./guards";
import { onboardingThen, safeNext } from "./next";
import { PASSWORD_MIN, checkEmail, checkName, checkNewPassword } from "./validate";

type RegisterField = "name" | "email" | "password";
const FIELDS: readonly RegisterField[] = ["name", "email", "password"];
const CHECKS: Record<RegisterField, (value: string) => string | undefined> = {
  name: checkName,
  email: checkEmail,
  password: checkNewPassword,
};

/** S2: sign up (AUTH-01), then signed straight in (AUTH-02). */
export function RegisterPage() {
  const { signUp } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));

  const [values, setValues] = useState<Record<RegisterField, string>>({
    name: "",
    email: "",
    password: "",
  });
  const [problem, setProblem] = useState<FormProblem<RegisterField>>({ fields: {} });
  const [submitting, setSubmitting] = useState(false);

  function update(field: RegisterField, value: string) {
    setValues((v) => ({ ...v, [field]: value }));
    // Once a field has shown an error, re-check it as the user types.
    if (problem.fields[field]) {
      setProblem((p) => ({ ...p, fields: { ...p.fields, [field]: CHECKS[field](value) } }));
    }
  }

  function checkOnBlur(field: RegisterField) {
    if (!values[field]) return; // don't scold an untouched field
    setProblem((p) => ({ ...p, fields: { ...p.fields, [field]: CHECKS[field](values[field]) } }));
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(
      FIELDS.map((f) => [f, CHECKS[f](values[f])]).filter(([, msg]) => msg),
    ) as FormProblem<RegisterField>["fields"];
    setProblem({ fields });
    if (Object.keys(fields).length > 0) return;

    setSubmitting(true);
    try {
      await signUp({ name: values.name.trim(), email: values.email.trim(), password: values.password });
      // S3: a new account answers a few questions first (T-106), then goes on.
      navigate(onboardingThen(next ?? HOME_AFTER_SIGN_IN), { replace: true });
    } catch (error) {
      setProblem(
        problemFrom(error, FIELDS, {
          email_taken: {
            fields: { email: "An account with this email already exists. Try logging in." },
          },
        }),
      );
    } finally {
      setSubmitting(false);
    }
  }

  const loginLink = next ? `/login?next=${encodeURIComponent(next)}` : "/login";

  return (
    <AuthLayout
      title="Create your account"
      subtitle={
        <>
          Already have one?{" "}
          <Link to={loginLink} className="font-medium text-brand-600 hover:underline">
            Log in
          </Link>
        </>
      }
    >
      {problem.form && (
        <p role="alert" className="mb-6 rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700">
          {problem.form}
        </p>
      )}
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-5">
        <Field
          label="Name"
          name="name"
          autoComplete="name"
          value={values.name}
          onChange={(e) => update("name", e.target.value)}
          onBlur={() => checkOnBlur("name")}
          error={problem.fields.name}
        />
        <Field
          label="Email"
          type="email"
          name="email"
          autoComplete="email"
          value={values.email}
          onChange={(e) => update("email", e.target.value)}
          onBlur={() => checkOnBlur("email")}
          error={problem.fields.email}
        />
        <Field
          label="Password"
          type="password"
          name="password"
          autoComplete="new-password"
          value={values.password}
          onChange={(e) => update("password", e.target.value)}
          onBlur={() => checkOnBlur("password")}
          hint={`At least ${PASSWORD_MIN} characters. Avoid common passwords.`}
          error={problem.fields.password}
        />
        <Button type="submit" size="lg" loading={submitting} className="mt-2 w-full">
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
