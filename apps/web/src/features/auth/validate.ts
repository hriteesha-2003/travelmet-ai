/**
 * Client-side checks that mirror the API's (AUTH-01), so mistakes show at once.
 * The API still checks everything; it alone knows the common-password list and
 * which emails are taken.
 */

export const PASSWORD_MIN = 8;
export const PASSWORD_MAX = 128;
export const NAME_MAX = 100;

// Deliberately loose: one @, something on each side, a dot in the domain.
// The API's email-validator has the final say.
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function checkEmail(value: string): string | undefined {
  const email = value.trim();
  if (!email) return "Enter your email address.";
  if (!EMAIL_SHAPE.test(email)) return "Enter an email address like name@example.com.";
  return undefined;
}

export function checkName(value: string): string | undefined {
  const name = value.trim();
  if (!name) return "Enter your name.";
  if (name.length > NAME_MAX) return `Use at most ${NAME_MAX} characters.`;
  return undefined;
}

/** For sign-up: the same length rules as the API. */
export function checkNewPassword(value: string): string | undefined {
  if (value.length < PASSWORD_MIN) return `Use at least ${PASSWORD_MIN} characters.`;
  if (value.length > PASSWORD_MAX) return `Use at most ${PASSWORD_MAX} characters.`;
  return undefined;
}

/** For sign-in: only "is it there". Rules may have changed since the account was made. */
export function checkPasswordPresent(value: string): string | undefined {
  return value ? undefined : "Enter your password.";
}
