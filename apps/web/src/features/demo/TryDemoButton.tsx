import { Eye } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { useAuth } from "@/features/auth/auth-context";
import { HOME_AFTER_SIGN_IN } from "@/features/auth/guards";
import { ApiError } from "@/lib/api/client";

/**
 * "Try the demo" (DISC-04, UC-05): one click into the read-only demo account, which
 * holds trips the planner really made. No email, no password, no LLM call (AC-13).
 */
export function TryDemoButton({ size = "md", block = false }: { size?: "md" | "lg"; block?: boolean }) {
  const { signInDemo } = useAuth();
  const navigate = useNavigate();
  const [opening, setOpening] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function open() {
    setOpening(true);
    setProblem(null);
    try {
      await signInDemo();
      navigate(HOME_AFTER_SIGN_IN, { replace: true });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Something went wrong. Please try again.");
      setOpening(false);
    }
  }

  return (
    <div className={block ? "w-full" : undefined}>
      <Button
        type="button"
        variant="secondary"
        size={size}
        loading={opening}
        onClick={open}
        className={block ? "w-full" : undefined}
      >
        {!opening && <Eye aria-hidden="true" />}
        Try the demo
      </Button>
      {problem && (
        <p role="alert" className="mt-2 text-small text-coral-700">
          {problem}
        </p>
      )}
    </div>
  );
}
