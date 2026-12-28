import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { apiFetch } from "@/lib/api/client";

import { AuthLayout } from "./AuthLayout";
import { Field } from "./Field";
import { type FormProblem, problemFrom } from "./form-errors";
import { checkNewPassword } from "./validate";

const INVALID = "This link is invalid or has expired. Links work once, for 30 minutes.";

/** AUTH-06, T-309: the page a reset link opens. A new password, then every sign-in ends. */
export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<FormProblem<"new_password">>({ fields: {} });
  const [saving, setSaving] = useState(false);
  const usable = token.length >= 20;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const error = checkNewPassword(password);
    setProblem({ fields: { new_password: error } });
    if (error) return;
    setSaving(true);
    try {
      await apiFetch("/auth/password/reset", {
        method: "POST",
        body: JSON.stringify({ token, new_password: password }),
      });
      navigate("/login?reset=1", { replace: true });
    } catch (failure) {
      setProblem(problemFrom(failure, ["new_password"], { reset_invalid: { form: INVALID } }));
      setSaving(false);
    }
  }

  const askAgain = (
    <Link to="/forgot-password" className="font-medium text-brand-600 hover:underline">
      Ask for a new link
    </Link>
  );

  return (
    <AuthLayout title="Choose a new password" subtitle="After this, you'll log in again on every device.">
      {!usable ? (
        <p role="alert" className="rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700">
          {INVALID} {askAgain}
        </p>
      ) : (
        <>
          {problem.form && (
            <p role="alert" className="mb-6 rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700">
              {problem.form} {problem.form === INVALID && askAgain}
            </p>
          )}
          <form noValidate onSubmit={onSubmit} className="flex flex-col gap-5">
            <Field
              label="New password"
              type="password"
              name="new_password"
              autoComplete="new-password"
              hint="At least 8 characters. Not a common password."
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={problem.fields.new_password}
            />
            <Button type="submit" size="lg" loading={saving} className="w-full">
              Save the new password
            </Button>
          </form>
        </>
      )}
    </AuthLayout>
  );
}
