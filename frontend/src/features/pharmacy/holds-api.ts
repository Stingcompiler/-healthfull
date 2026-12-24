/**
 * Hooks of batches on hold and of the temperature log (ADR 0037). What may be held, released
 * or given is the server's decision: these only fetch, send and refresh.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/lib/api/client";

import { PAGE_SIZE, pharmacyKeys } from "./api";
import type {
  BatchHoldIn,
  HoldReleaseIn,
  HoldStatus,
  TemperatureCorrectionIn,
  TemperaturePointIn,
  TemperaturePointUpdate,
  TemperatureReadingIn,
  TemperatureReviewIn,
} from "./types";

export const holdKeys = {
  list: (status: HoldStatus | undefined, q: string, page: number) => ["pharmacy", "holds", status, q, page] as const,
  one: (holdId: number) => ["pharmacy", "hold", holdId] as const,
  recipients: (holdId: number) => ["pharmacy", "hold-recipients", holdId] as const,
  batches: (q: string) => ["pharmacy", "batch-search", q] as const,
  points: ["pharmacy", "temperature", "points"] as const,
  log: (pointId: number, days: number) => ["pharmacy", "temperature", "log", pointId, days] as const,
  affected: (pointId: number) => ["pharmacy", "temperature", "affected", pointId] as const,
};

function useChange<TVars, TData>(fn: (vars: TVars) => Promise<TData>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    // Also after a refusal: what the screen showed is then no longer so.
    onSettled: () => queryClient.invalidateQueries({ queryKey: pharmacyKeys.all }),
  });
}

// --- holds ------------------------------------------------------------------------------------

export function useHolds(status: HoldStatus | undefined, q: string, page: number) {
  const term = q.trim();
  return useQuery({
    queryKey: holdKeys.list(status, term, page),
    queryFn: () =>
      unwrap(
        api.GET("/api/pharmacy/holds", {
          params: { query: { status: status ?? null, q: term || null, page, page_size: PAGE_SIZE } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useHold(holdId: number) {
  return useQuery({
    queryKey: holdKeys.one(holdId),
    queryFn: () => unwrap(api.GET("/api/pharmacy/holds/{hold_id}", { params: { path: { hold_id: holdId } } })),
  });
}

/** The patients who were given the batch; needs `patients.view`. */
export function useHoldRecipients(holdId: number, enabled: boolean) {
  return useQuery({
    queryKey: holdKeys.recipients(holdId),
    queryFn: () =>
      unwrap(api.GET("/api/pharmacy/holds/{hold_id}/recipients", { params: { path: { hold_id: holdId } } })),
    enabled,
  });
}

export function useBatchSearch(q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: holdKeys.batches(term),
    queryFn: () => unwrap(api.GET("/api/pharmacy/batches", { params: { query: { q: term } } })),
    enabled: term.length > 0,
    placeholderData: keepPreviousData,
  });
}

export function usePlaceHold() {
  return useChange((body: BatchHoldIn) => unwrap(api.POST("/api/pharmacy/holds", { body })));
}

export function useReleaseHold() {
  return useChange(({ holdId, body }: { holdId: number; body: HoldReleaseIn }) =>
    unwrap(api.POST("/api/pharmacy/holds/{hold_id}/release", { params: { path: { hold_id: holdId } }, body })),
  );
}

// --- temperature --------------------------------------------------------------------------------

export function useTemperaturePoints() {
  return useQuery({
    queryKey: holdKeys.points,
    queryFn: () => unwrap(api.GET("/api/pharmacy/temperature/points")),
    refetchInterval: 5 * 60_000,
  });
}

export function useTemperatureLog(pointId: number, days: number) {
  return useQuery({
    queryKey: holdKeys.log(pointId, days),
    queryFn: () =>
      unwrap(
        api.GET("/api/pharmacy/temperature/points/{point_id}/log", {
          params: { path: { point_id: pointId }, query: { days } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/** What is kept at a place, asked again each time the review opens. */
export function useTemperatureAffected(pointId: number) {
  return useQuery({
    queryKey: holdKeys.affected(pointId),
    queryFn: () =>
      unwrap(
        api.GET("/api/pharmacy/temperature/points/{point_id}/affected", { params: { path: { point_id: pointId } } }),
      ),
    staleTime: 0,
  });
}

export function useCreatePoint() {
  return useChange((body: TemperaturePointIn) => unwrap(api.POST("/api/pharmacy/temperature/points", { body })));
}

export function useUpdatePoint() {
  return useChange(({ pointId, body }: { pointId: number; body: TemperaturePointUpdate }) =>
    unwrap(api.PUT("/api/pharmacy/temperature/points/{point_id}", { params: { path: { point_id: pointId } }, body })),
  );
}

export function useRecordReading() {
  return useChange(({ pointId, body }: { pointId: number; body: TemperatureReadingIn }) =>
    unwrap(
      api.POST("/api/pharmacy/temperature/points/{point_id}/readings", {
        params: { path: { point_id: pointId } },
        body,
      }),
    ),
  );
}

export function useCorrectReading() {
  return useChange(({ readingId, body }: { readingId: number; body: TemperatureCorrectionIn }) =>
    unwrap(
      api.POST("/api/pharmacy/temperature/readings/{reading_id}/correct", {
        params: { path: { reading_id: readingId } },
        body,
      }),
    ),
  );
}

export function useReviewPoint() {
  return useChange(({ pointId, body }: { pointId: number; body: TemperatureReviewIn }) =>
    unwrap(
      api.POST("/api/pharmacy/temperature/points/{point_id}/review", {
        params: { path: { point_id: pointId } },
        body,
      }),
    ),
  );
}
