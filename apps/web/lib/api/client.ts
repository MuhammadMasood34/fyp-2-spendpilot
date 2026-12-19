import createClient from "openapi-fetch";
import { offline, toApiError } from "./errors";
import type { components, paths } from "./schema";
import { supabase } from "@/lib/supabase";

type Schemas = components["schemas"];
export type Me = Schemas["Me"];
export type Organization = Schemas["OrganizationOut"];
export type Project = Schemas["ProjectOut"];
export type Client = Schemas["ClientOut"];
export type Invitation = Schemas["InvitationOut"];
export type InvitationCreated = Schemas["InvitationCreated"];
export type Role = Schemas["Role"];
export type InboxRow = Schemas["DocumentRow"];
export type InboxDocument = Schemas["DocumentOut"];
export type DocumentStatus = Schemas["DocumentStatus"];
export type Receipt = Schemas["ReceiptOut"];
export type ReceiptEdit = Schemas["ReceiptEdit"];
export type CheckedField = Schemas["FieldOut"];
export type FieldName = keyof Schemas["FieldsOut"];
export type Doubt = Schemas["Doubt"];
export type TraceEvent = Schemas["EventOut"];
export type Account = Schemas["AccountOut"];
export type Charge = Schemas["ChargeOut"];
export type ChargeDetail = Schemas["ChargeDetail"];
export type ChargeStatus = Schemas["ChargeStatus"];
export type Match = Schemas["MatchOut"];
export type MatchReasons = Schemas["MatchReasons"];
export type ReceiptMatch = Schemas["ReceiptMatch"];
export type StatementMapping = Schemas["StatementMapping"];
export type StatementPreview = Schemas["StatementPreview"];
export type MissingRate = Schemas["MissingRate"];
export type RateIn = Schemas["RateIn"];
export type Problem = Schemas["Problem"];

// make demo serves the API at this page's own address, under /v1, so the links are relative.
export const api = createClient<paths>({
  baseUrl: process.env.NEXT_PUBLIC_SAME_ORIGIN === "1" ? "" : process.env.NEXT_PUBLIC_API_URL,
});

api.use({
  async onRequest({ request }) {
    const { data } = await supabase().auth.getSession();
    if (data.session) request.headers.set("Authorization", `Bearer ${data.session.access_token}`);
    return request;
  },
});

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Wait for a call and return its data, or throw an ApiError. */
export async function send<T>(call: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await call;
  } catch {
    throw offline();
  }
  if (!result.response.ok || result.data === undefined) {
    throw toApiError(result.response.status, result.error);
  }
  return result.data;
}
