import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { TryDemoButton } from "@/features/demo/TryDemoButton";

import { useAuth } from "./auth-context";
import { AuthLayout } from "./AuthLayout";
import { Field } from "./Field";
import { problemFrom, type FormProblem } from "./form-errors";
import { HOME_AFTER_SIGN_IN } from "./guards";
import { safeNext } from "./next";
import { checkEmail, checkPasswordPresent } from "./validate";

type LoginField = "email" | "password";
const FIELDS: readonly LoginField[] = ["email", "password"];

function validate(email: string, password: string): FormProblem<LoginField> {
  const fields = { email: checkEmail(email), password: checkPasswordPresent(password) };
  return { fields: Object.fromEntries(Object.entries(fields).filter(([, v]) => v)) };
}

/** S2: log in (AUTH-02). */
export function LoginPage() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const expired = params.get("expired") === "1";
  const wasReset = params.get("reset") === "1"; // after a password reset (AUTH-06, T-309)

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<FormProblem<LoginField>>({ fields: {} });
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const local = validate(email, password);
    setProblem(local);
    if (Object.keys(local.fields).length > 0) return;

    setSubmitting(true);
    try {
      await signIn({ email: email.trim(), password });
      navigate(next ?? HOME_AFTER_SIGN_IN, { replace: true });
    } catch (error) {
      setProblem(problemFrom(error, FIELDS));
      setPassword("");
    } finally {
      setSubmitting(false);
    }
  }

  const registerLink = next ? `/register?next=${encodeURIComponent(next)}` : "/register";

  return (
    <AuthLayout
      title="Welcome back"
      subtitle={
        <>
          New to Travelmet?{" "}
          <Link to={registerLink} className="font-medium text-brand-600 hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      {expired && !problem.form && (
        <p role="status" className="mb-6 rounded-input bg-tint-200 px-4 py-3 text-small text-ink-900">
          Your session ended. Please log in again.
        </p>
      )}
      {wasReset && !problem.form && (
        <p role="status" className="mb-6 rounded-input bg-brand-50 px-4 py-3 text-small text-ink-900">
          Your password was changed. Log in with the new one.
        </p>
      )}
      {problem.form && (
        <p role="alert" className="mb-6 rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700">
          {problem.form}
        </p>
      )}
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-5">
        <Field
          label="Email"
          type="email"
          name="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          onBlur={() => email && setProblem((p) => ({ ...p, fields: { ...p.fields, email: checkEmail(email) } }))}
          error={problem.fields.email}
        />
        <Field
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={problem.fields.password}
        />
        <Link to="/forgot-password" className="-mt-2 self-start text-small font-medium text-brand-600 hover:underline">
          Forgot your password?
        </Link>
        <Button type="submit" size="lg" loading={submitting} className="mt-2 w-full">
          Log in
        </Button>
      </form>
      <div className="mt-8 border-t border-line pt-6">
        <p className="mb-3 text-small text-ink-600">Just looking? Open trips the planner already made.</p>
        <TryDemoButton size="lg" block />
      </div>
    </AuthLayout>
  );
}
