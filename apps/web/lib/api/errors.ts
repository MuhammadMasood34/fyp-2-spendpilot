/** Every failure becomes one of these. The message is always safe and useful to show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const offline = () =>
  new ApiError(
    0,
    "offline",
    "We can't reach SpendPilot. Check your internet connection, then try again.",
  );

export function toApiError(status: number, body: unknown): ApiError {
  if (typeof body === "object" && body !== null && "code" in body && "message" in body) {
    const { code, message } = body;
    const field = "field" in body && typeof body.field === "string" ? body.field : undefined;
    if (typeof code === "string" && typeof message === "string") {
      return new ApiError(status, code, message, field);
    }
  }
  return new ApiError(status, "unknown", "Something went wrong. Try again in a moment.");
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again in a moment.";
}

export const hasCode = (error: unknown, code: string) =>
  error instanceof ApiError && error.code === code;
