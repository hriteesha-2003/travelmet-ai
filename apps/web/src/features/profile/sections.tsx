import { type FormEvent, type ReactNode, useId, useState } from "react";

import { Button } from "@/design-system/primitives/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/design-system/primitives/dialog";
import { toast } from "@/design-system/primitives/toast";
import { useAuth } from "@/features/auth/auth-context";
import { Field } from "@/features/auth/Field";
import { type FormProblem, problemFrom } from "@/features/auth/form-errors";
import { checkName, checkNewPassword, checkPasswordPresent } from "@/features/auth/validate";
import { PreferenceControl } from "@/features/preferences/PreferenceControl";
import { complete, type PreferenceField, usePreferences, useSavePreferences } from "@/features/preferences/preferences";
import { QUESTIONS, STEPS } from "@/features/preferences/questions";
import { Skeleton } from "@/design-system/primitives/skeleton";
import type { Preferences, UserPublic } from "@/lib/api/generated";

import { useChangePassword, useDeleteAccount, useRename } from "./account";

const ALERT = "rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700";
const WRONG = { wrong_password: { fields: { password: "Your password is incorrect." } } };

/** One S11 section: a heading, what it is for, and its content. */
export function Section({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-5 rounded-card border border-line bg-surface p-5 sm:p-6">
      <div className="flex flex-col gap-1">
        <h2 id={id} className="font-display text-h3 text-ink-900">
          {title}
        </h2>
        {description && <p className="text-small text-ink-600">{description}</p>}
      </div>
      {children}
    </section>
  );
}

/** PREF-05: the name; the email is shown, not changed. */
export function DetailsSection({ user }: { user: UserPublic }) {
  const { updateUser } = useAuth();
  const rename = useRename();
  const [name, setName] = useState(user.name);
  const [problem, setProblem] = useState<FormProblem<"name">>({ fields: {} });
  const since = new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" }).format(
    new Date(user.created_at),
  );

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const error = checkName(name);
    setProblem({ fields: { name: error } });
    if (error) return;
    rename.mutate(name.trim(), {
      onSuccess: (saved) => {
        updateUser(saved);
        setName(saved.name);
        toast.success("Name saved.");
      },
      onError: (failure) => setProblem(problemFrom(failure, ["name"])),
    });
  }

  return (
    <Section title="Personal details">
      <dl className="grid gap-x-6 gap-y-1 text-small sm:grid-cols-[auto_1fr]">
        <dt className="text-ink-600">Email</dt>
        <dd className="break-words text-ink-900">{user.email}</dd>
        <dt className="text-ink-600">Member since</dt>
        <dd className="text-ink-900">{since}</dd>
      </dl>
      {problem.form && (
        <p role="alert" className={ALERT}>
          {problem.form}
        </p>
      )}
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <Field
          label="Name"
          name="name"
          autoComplete="name"
          className="flex-1"
          value={name}
          onChange={(e) => setName(e.target.value)}
          error={problem.fields.name}
        />
        <Button type="submit" variant="secondary" loading={rename.isPending} className="sm:mt-7">
          Save name
        </Button>
      </form>
    </Section>
  );
}

const FIELDS: PreferenceField[] = [...STEPS, "access_flags"];

/** S11's preferences editor: onboarding's questions and controls, all on one page (PREF-02). */
export function PreferencesSection() {
  const saved = usePreferences();
  const save = useSavePreferences();
  const [edits, setEdits] = useState<Required<Preferences> | null>(null);
  const ids = useId();

  if (saved.isPending) return <Skeleton className="h-64 w-full rounded-card" />;
  const values = edits ?? complete(saved.data);
  const when = saved.data?.saved_at
    ? `Saved ${new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(saved.data.saved_at))}.`
    : "Not saved yet.";

  return (
    <Section title="Preferences" description={`New trips start with these. ${when}`}>
      {saved.isError && (
        <p role="alert" className={ALERT}>
          Your saved preferences couldn't be loaded. Saving here replaces them.
        </p>
      )}
      {FIELDS.map((field) => (
        <div key={field} className="flex flex-col gap-2">
          <h3 id={`${ids}-${field}`} className="font-medium text-ink-900">
            {QUESTIONS[field].title}
          </h3>
          {QUESTIONS[field].hint && (
            <p id={`${ids}-${field}-hint`} className="text-small text-ink-600">
              {QUESTIONS[field].hint}
            </p>
          )}
          <PreferenceControl
            field={field}
            value={values}
            onChange={setEdits}
            labelledBy={`${ids}-${field}`}
            describedBy={QUESTIONS[field].hint ? `${ids}-${field}-hint` : undefined}
          />
        </div>
      ))}
      {save.isError && (
        <p role="alert" className={ALERT}>
          Your preferences couldn't be saved. {save.error.message} Please try again.
        </p>
      )}
      <Button
        className="self-start"
        loading={save.isPending}
        disabled={edits === null}
        onClick={() =>
          save.mutate(values, {
            onSuccess: () => {
              setEdits(null);
              toast.success("Preferences saved. New trips start with them.");
            },
          })
        }
      >
        Save preferences
      </Button>
    </Section>
  );
}

type PasswordField = "current_password" | "new_password";

/** AUTH-05: needs the current password; other devices are signed out. */
export function PasswordSection() {
  const change = useChangePassword();
  const [values, setValues] = useState<Record<PasswordField, string>>({ current_password: "", new_password: "" });
  const [problem, setProblem] = useState<FormProblem<PasswordField>>({ fields: {} });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = {
      current_password: checkPasswordPresent(values.current_password),
      new_password: checkNewPassword(values.new_password),
    };
    setProblem({ fields });
    if (fields.current_password || fields.new_password) return;
    change.mutate(values, {
      onSuccess: () => {
        setValues({ current_password: "", new_password: "" });
        toast.success("Password changed. Other devices are signed out.");
      },
      onError: (failure) =>
        setProblem(
          problemFrom(failure, ["current_password", "new_password"], {
            wrong_password: { fields: { current_password: "Your current password is incorrect." } },
          }),
        ),
    });
  }

  return (
    <Section title="Password" description="Changing it signs you out on every other device.">
      {problem.form && (
        <p role="alert" className={ALERT}>
          {problem.form}
        </p>
      )}
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4">
        <Field
          label="Current password"
          type="password"
          name="current_password"
          autoComplete="current-password"
          value={values.current_password}
          onChange={(e) => setValues((v) => ({ ...v, current_password: e.target.value }))}
          error={problem.fields.current_password}
        />
        <Field
          label="New password"
          type="password"
          name="new_password"
          autoComplete="new-password"
          hint="At least 8 characters. Not a common password."
          value={values.new_password}
          onChange={(e) => setValues((v) => ({ ...v, new_password: e.target.value }))}
          error={problem.fields.new_password}
        />
        <Button type="submit" variant="secondary" loading={change.isPending} className="self-start">
          Change password
        </Button>
      </form>
    </Section>
  );
}

/** AUTH-07: everything, now, after the password; there is no undo. */
export function DeleteSection() {
  const { signOut } = useAuth();
  const remove = useDeleteAccount();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<FormProblem<"password">>({ fields: {} });

  function onOpenChange(next: boolean) {
    setOpen(next);
    if (!next) {
      setPassword("");
      setProblem({ fields: {} });
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const error = checkPasswordPresent(password);
    setProblem({ fields: { password: error } });
    if (error) return;
    remove.mutate(password, {
      onSuccess: async () => {
        toast.success("Your account and everything in it were deleted.");
        // Home, not "log in and come back": there's no account to come back to. The
        // server's session went with the account; this ends the page's.
        await signOut("/").catch(() => undefined);
      },
      onError: (failure) => setProblem(problemFrom(failure, ["password"], WRONG)),
    });
  }

  return (
    <Section
      title="Delete account"
      description="Deletes your account with all its trips, plans, preferences and sign-ins, now. It can't be undone."
    >
      <Dialog open={open} onOpenChange={onOpenChange}>
        <Button variant="danger" className="self-start" onClick={() => setOpen(true)}>
          Delete account…
        </Button>
        <DialogContent>
          <form noValidate onSubmit={onSubmit} className="flex flex-col gap-5">
            <DialogHeader>
              <DialogTitle>Delete your account?</DialogTitle>
              <DialogDescription>
                Your trips, every plan and version, your preferences and your sign-ins are deleted now. Enter your
                password to confirm.
              </DialogDescription>
            </DialogHeader>
            {problem.form && (
              <p role="alert" className={ALERT}>
                {problem.form}
              </p>
            )}
            <Field
              label="Password"
              type="password"
              name="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={problem.fields.password}
            />
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="secondary">
                  Keep my account
                </Button>
              </DialogClose>
              <Button type="submit" variant="danger" loading={remove.isPending}>
                Delete my account
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </Section>
  );
}
