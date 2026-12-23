/**
 * TanStack Query hooks of the doctor share module (ARCHITECTURE 5.5). Every rule and every
 * amount is the server's: these hooks only fetch, send and refresh what the screens show.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/lib/api/client";

import type { ShareKind, SharePerformerIn, ShareRuleIn } from "./types";

const all = ["doctor-shares"] as const;

/** Page size of the line lists. */
export const PAGE_SIZE = 25;

/** Whose statement a screen reads: any doctor's, or the reader's own. */
export type Scope = "all" | "mine";

/** The download address of a statement's workbook (a plain link: the session cookie goes with it). */
export function exportUrl(statementId: number, language: "ar" | "en"): string {
  return `/api/doctor_shares/statements/${String(statementId)}/export?language=${language}`;
}

// --- reads ------------------------------------------------------------------------------------

export function useShareOptions(enabled = true) {
  return useQuery({
    queryKey: [...all, "options"],
    queryFn: () => unwrap(api.GET("/api/doctor_shares/options")),
    staleTime: 60_000,
    enabled,
  });
}

export function useShareRules() {
  return useQuery({
    queryKey: [...all, "rules"],
    queryFn: () => unwrap(api.GET("/api/doctor_shares/rules")),
  });
}

export function useShareMonth(month: string) {
  return useQuery({
    queryKey: [...all, "month", month],
    queryFn: () => unwrap(api.GET("/api/doctor_shares/month", { params: { query: { month } } })),
    placeholderData: keepPreviousData,
  });
}

export function useUnassigned(filters: { month: string; kind?: ShareKind; page: number }) {
  return useQuery({
    queryKey: [...all, "unassigned", filters],
    queryFn: () =>
      unwrap(
        api.GET("/api/doctor_shares/unassigned", {
          params: {
            query: { month: filters.month, kind: filters.kind ?? null, page: filters.page, page_size: PAGE_SIZE },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useStatement(scope: Scope, statementId: number) {
  const params = { params: { path: { statement_id: statementId } } };
  return useQuery({
    queryKey: [...all, "statement", scope, statementId],
    queryFn: () =>
      scope === "mine"
        ? unwrap(api.GET("/api/doctor_shares/mine/{statement_id}", params))
        : unwrap(api.GET("/api/doctor_shares/statements/{statement_id}", params)),
  });
}

export function useStatementLines(scope: Scope, statementId: number, page: number) {
  const params = {
    params: { path: { statement_id: statementId }, query: { page, page_size: PAGE_SIZE } },
  };
  return useQuery({
    queryKey: [...all, "lines", scope, statementId, page],
    queryFn: () =>
      scope === "mine"
        ? unwrap(api.GET("/api/doctor_shares/mine/{statement_id}/lines", params))
        : unwrap(api.GET("/api/doctor_shares/statements/{statement_id}/lines", params)),
    placeholderData: keepPreviousData,
  });
}

export function useMyStatements(page: number) {
  return useQuery({
    queryKey: [...all, "mine", page],
    queryFn: () => unwrap(api.GET("/api/doctor_shares/mine", { params: { query: { page, page_size: PAGE_SIZE } } })),
    placeholderData: keepPreviousData,
  });
}

// --- commands ---------------------------------------------------------------------------------

/**
 * Every command refreshes the module's reads, refused ones too: an approval refused because the
 * amounts changed has just brought the draft up to date, and the screen must show it.
 */
function useShareMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: all });
    },
  });
}

const statement = (statementId: number) => ({ params: { path: { statement_id: statementId } } });

export function useCreateRule() {
  return useShareMutation((body: ShareRuleIn) => unwrap(api.POST("/api/doctor_shares/rules", { body })));
}

export function useEndRule() {
  return useShareMutation(({ ruleId, lastDay }: { ruleId: number; lastDay: string }) =>
    unwrap(
      api.POST("/api/doctor_shares/rules/{rule_id}/end", {
        params: { path: { rule_id: ruleId } },
        body: { last_day: lastDay },
      }),
    ),
  );
}

export function useCancelRule() {
  return useShareMutation((ruleId: number) =>
    unwrap(api.DELETE("/api/doctor_shares/rules/{rule_id}", { params: { path: { rule_id: ruleId } } })),
  );
}

export function usePrepareStatements() {
  return useShareMutation(({ month, doctorId }: { month: string; doctorId?: number }) =>
    unwrap(api.POST("/api/doctor_shares/statements", { body: { month, doctor_id: doctorId ?? null } })),
  );
}

export function useApproveStatement() {
  return useShareMutation(({ statementId, seenNet }: { statementId: number; seenNet: string }) =>
    unwrap(
      api.POST("/api/doctor_shares/statements/{statement_id}/approve", {
        ...statement(statementId),
        body: { seen_net: seenNet },
      }),
    ),
  );
}

export function useDiscardStatement() {
  const queryClient = useQueryClient();
  return useShareMutation(async (statementId: number) => {
    await unwrap(api.DELETE("/api/doctor_shares/statements/{statement_id}", statement(statementId)));
    // The draft is gone: refreshing the page that still shows it would only answer "not found".
    queryClient.removeQueries({ queryKey: [...all, "statement", "all", statementId] });
    queryClient.removeQueries({ queryKey: [...all, "lines", "all", statementId] });
  });
}

export function useRecordPerformer() {
  return useShareMutation((body: SharePerformerIn) => unwrap(api.POST("/api/doctor_shares/performers", { body })));
}
