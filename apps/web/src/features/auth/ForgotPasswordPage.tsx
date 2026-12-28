import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { apiFetch } from "@/lib/api/client";

import { AuthLayout } from "./AuthLayout";
import { Field } from "./Field";
import { type FormProblem, problemFrom } from "./form-errors";
import { checkEmail } from "./validate";

/**
 * AUTH-06, T-309: ask for a reset link. The answer is the same whether or not the
 * email has an account, so this page never says which.
 */
export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [problem, setProblem] = useState<FormProblem<"email">>({ fields: {} });
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const error = checkEmail(email);
    setProblem({ fields: { email: error } });
    if (error) return;
    setSending(true);
    try {
      await apiFetch("/auth/password/reset-request", {
        method: "POST",
        body: JSON.stringify({ email: email.trim() }),
      });
      setSent(true);
    } catch (failure) {
      setProblem(
        problemFrom(failure, ["email"], {
          reset_unavailable: {
            form: "Password reset by email isn't available on this server yet. Contact the site's operator.",
          },
        }),
      );
    } finally {
      setSending(false);
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle={
        <>
          Remembered it?{" "}
          <Link to="/login" className="font-medium text-brand-600 hover:underline">
            Log in
          </Link>
        </>
      }
    >
      {sent ? (
        <div role="status" className="flex flex-col gap-3 rounded-input bg-brand-50 px-4 py-4 text-ink-900">
          <p className="font-medium">Check your email.</p>
          <p className="text-small">
            If there's an account for {email.trim()}, we've sent it a link to choose a new password. The link works
            once, for 30 minutes.
          </p>
          {import.meta.env.DEV && (
            <p className="text-small text-ink-600">Development: the link is in the API's log, not in an email.</p>
          )}
        </div>
      ) : (
        <>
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
              hint="We'll send a link to choose a new password."
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              error={problem.fields.email}
            />
            <Button type="submit" size="lg" loading={sending} className="w-full">
              Send the link
            </Button>
          </form>
        </>
      )}
    </AuthLayout>
  );
}
