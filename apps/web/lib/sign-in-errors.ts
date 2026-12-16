import { isAuthError, isAuthRetryableFetchError } from "@supabase/supabase-js";

const MESSAGES: Record<string, string> = {
  invalid_credentials: "That email and password don't match. Check both and try again.",
  user_already_exists: "That email already has an account. Sign in instead.",
  email_exists: "That email already has an account. Sign in instead.",
  weak_password: "That password is too easy to guess. Use a longer one.",
  email_address_invalid: "That email address isn't accepted. Use a real one.",
  email_address_not_authorized:
    "Supabase can't send email to that address yet. Turn off Confirm email while developing.",
  email_not_confirmed: "Confirm your email first. Open the link we sent you.",
  over_email_send_rate_limit: "Too many emails were sent. Wait an hour, then try again.",
  over_request_rate_limit: "Too many tries. Wait a few minutes, then try again.",
  signup_disabled: "New accounts are turned off right now.",
  email_provider_disabled: "Signing in with an email address is turned off right now.",
};

export function signInMessage(error: unknown): string {
  if (isAuthRetryableFetchError(error)) {
    return "We can't reach the sign-in service. Check your internet connection, then try again.";
  }
  const code = isAuthError(error) ? error.code : undefined;
  return (code && MESSAGES[code]) || "We couldn't sign you in. Try again in a moment.";
}
