/**
 * Lines paid by a transfer nobody has confirmed yet (ADR 0033). The desk asks for them often
 * while some wait, so a confirmation releases the patient within seconds, and rarely otherwise.
 */
export const AWAITING_REFRESH_MS = 10_000;
export const AWAITING_IDLE_MS = 30_000;

export function awaitingInterval(query: { state: { data: readonly unknown[] | undefined } }): number {
  return query.state.data?.length ? AWAITING_REFRESH_MS : AWAITING_IDLE_MS;
}
