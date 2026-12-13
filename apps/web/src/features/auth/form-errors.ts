import { ApiError } from "@/lib/api/client";

export type FieldErrors<F extends string> = Partial<Record<F, string>>;

export interface FormProblem<F extends string> {
  fields: FieldErrors<F>;
  /** Shown above the form when the problem is not about one field. */
  form?: string;
}

interface ValidationField {
  loc?: unknown;
  msg?: unknown;
}

/**
 * Turns an API error into messages next to the right fields (inline validation, S2).
 * A 422 lists fields as {loc: ["body", "password"], msg}; anything else becomes one
 * message for the whole form.
 */
export function problemFrom<F extends string>(
  error: unknown,
  known: readonly F[],
  overrides: Partial<Record<string, Partial<FormProblem<F>>>> = {},
): FormProblem<F> {
  if (!(error instanceof ApiError)) {
    return { fields: {}, form: "Something went wrong. Please try again." };
  }
  const override = overrides[error.code];
  if (override) return { fields: override.fields ?? {}, form: override.form };

  if (error.code === "validation_error") {
    const fields: FieldErrors<F> = {};
    const listed = Array.isArray(error.details.fields) ? (error.details.fields as ValidationField[]) : [];
    for (const item of listed) {
      const name = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : undefined;
      if (typeof name === "string" && (known as readonly string[]).includes(name)) {
        fields[name as F] ??= typeof item.msg === "string" ? item.msg : "This value is not valid.";
      }
    }
    if (Object.keys(fields).length > 0) return { fields };
  }
  if (error.code === "network_error" || error.status >= 500) {
    return { fields: {}, form: "We couldn't reach Travelmet. Check your connection and try again." };
  }
  return { fields: {}, form: error.message };
}
