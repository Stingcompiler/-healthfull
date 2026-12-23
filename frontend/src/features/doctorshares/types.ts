/** Named aliases of the doctor share API schemas (generated from openapi.json, never hand-written). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];

export type ShareDoctor = S["DoctorShareDoctorOut"];
export type ShareService = S["DoctorShareServiceOut"];
export type ShareOptions = S["DoctorShareOptionsOut"];
export type ShareRule = S["DoctorShareRuleOut"];
export type ShareRuleIn = S["DoctorShareRuleIn"];
export type ShareMonth = S["DoctorShareMonthOut"];
export type ShareMonthRow = S["DoctorShareMonthRowOut"];
export type ShareStatement = S["DoctorShareStatementOut"];
export type ShareStatementDetail = S["DoctorShareStatementDetailOut"];
export type ShareByService = S["DoctorShareByServiceOut"];
export type ShareLine = S["DoctorShareLineOut"];
/** The terms a rule or a statement line carries. */
export type ShareTerms = Pick<ShareRule, "method" | "percent" | "amount" | "basis">;
export type ShareUnassigned = S["DoctorShareUnassignedOut"];
export type SharePerformerIn = S["DoctorSharePerformerIn"];

export const SHARE_KINDS = ["consultation", "procedure", "lab"] as const satisfies readonly ShareRule["service_kind"][];
export type ShareKind = (typeof SHARE_KINDS)[number];
