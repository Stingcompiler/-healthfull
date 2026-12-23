import { BadgeCheck, FileSpreadsheet, SearchCheck, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";
import { cn } from "@/lib/utils";

import {
  PAGE_SIZE,
  useBankStatements,
  useConfirmSelection,
  useConfirmWithDeposit,
  useRemoveStatement,
  useStatementMatches,
  useUnclaimedDeposits,
} from "../api";
import { useNames } from "../lib/use-names";
import type { BankDeposit, BankStatement, MatchCandidate, SelectionResult, StatementMatch } from "../types";
import { NoteDialog } from "./NoteDialog";
import { Pager } from "./Pager";
import { UnreadRows } from "./UnreadRows";

/** Loading, error, empty and pages of one list: the same for every list of the screen. */
function ListState({
  query,
  empty,
  page,
  onPage,
  children,
}: {
  query: { isPending: boolean; isError: boolean; error: unknown; data?: { count: number } };
  empty: string;
  page: number;
  onPage: (page: number) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation("errors");
  const translateError = useTranslateError();
  if (query.isError)
    return (
      <AlertCard variant="danger" live title={t("title")}>
        {translateError(query.error)}
      </AlertCard>
    );
  if (query.isPending) return <Skeleton className="h-40 w-full" />;
  const count = query.data?.count ?? 0;
  if (count === 0) return <EmptyState size="compact" icon={<SearchCheck />} title={empty} />;
  return (
    <>
      {children}
      <Pager page={page} pageSize={PAGE_SIZE} count={count} onPage={onPage} />
    </>
  );
}

/** The text beside an amount or a button: with too little room for both, the other goes below. */
const TEXT_BESIDE = "min-w-0 grow basis-56";

/** The payment as the cashier recorded it. */
function Claim({ match, className }: { match: StatementMatch; className?: string }) {
  const { t } = useTranslation("cashier");
  const names = useNames();
  const p = match.payment;
  return (
    <span className={cn("flex min-w-0 flex-col gap-1 text-sm", className)}>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <bdi className="num font-semibold text-fg">{p.number}</bdi>
        <StatusBadge status={p.verification === "pending" ? "pending_verification" : p.verification} size="sm" />
        <span>{names.patient(p.patient)}</span>
      </span>
      <span className="flex flex-wrap gap-x-3 gap-y-1 text-muted">
        <span>
          {t("statement.reference")}: <bdi className="num break-all text-fg">{p.reference}</bdi>
        </span>
        <DateText value={p.transfer_date ?? p.created_at} format="date" />
        {p.sender_name ? <bdi>{p.sender_name}</bdi> : null}
      </span>
      {match.self_recorded && p.verification === "pending" ? (
        <span className="text-xs text-muted">{t("transfers.selfRecorded")}</span>
      ) : null}
    </span>
  );
}

/** A row of the bank's file, as the bank wrote it. */
function Deposit({ deposit, className, children }: { deposit: BankDeposit; className?: string; children?: ReactNode }) {
  const { t } = useTranslation("cashier");
  return (
    <span className={cn("flex min-w-0 flex-col gap-1 text-sm", className)}>
      <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <DateText value={deposit.booked_on} format="date" />
        {deposit.reference ? <bdi className="num break-all text-fg">{deposit.reference}</bdi> : null}
        {deposit.reference_damaged ? <Badge variant="warning">{t("statement.deposit.damaged")}</Badge> : null}
        {children}
      </span>
      <span className="break-words text-muted" data-testid="deposit-text">
        <bdi>{[deposit.description, deposit.sender].filter(Boolean).join(" · ")}</bdi>
      </span>
      <span className="text-xs text-muted">
        {t("statement.deposit.where", { statement: deposit.statement_id, row: deposit.row_no })}
      </span>
    </span>
  );
}

/** Exact matches: ticked by a person, then confirmed together with one note. */
export function ReadyList({ bank }: { bank: string }) {
  const { t } = useTranslation(["cashier", "errors"]);
  const translateError = useTranslateError();
  const canConfirm = usePermission("payments.confirm_transfer");
  const [page, setPage] = useState(1);
  const query = useStatementMatches(bank, "ready", page, true);
  const confirm = useConfirmSelection();
  const [chosen, setChosen] = useState<ReadonlySet<number>>(new Set());
  const [asking, setAsking] = useState(false);
  const [result, setResult] = useState<{ outcome: SelectionResult; numbers: Map<number, string> } | null>(null);

  const items = query.data?.items ?? [];
  const open = canConfirm ? items.filter((m) => !m.self_recorded && m.candidates[0]) : [];
  const picked = open.filter((m) => chosen.has(m.payment.id));
  const refused = result?.outcome.results.filter((r) => r.code !== null) ?? [];
  const toggle = (ids: readonly number[], on: boolean) => {
    const next = new Set(chosen);
    for (const id of ids) {
      if (on) next.add(id);
      else next.delete(id);
    }
    setChosen(next);
  };

  return (
    <div className="flex flex-col gap-3">
      {result ? (
        <AlertCard
          variant={refused.length > 0 ? "warning" : "success"}
          live
          title={t("statement.ready.done", { count: result.outcome.confirmed })}
          onDismiss={() => {
            setResult(null);
          }}
        >
          {refused.length > 0 ? (
            <ul className="list-disc ps-5" data-testid="selection-refused">
              {refused.map((r) => (
                <li key={r.payment_id}>
                  <bdi className="num">{result.numbers.get(r.payment_id)}</bdi>: {translateError(r.code)}
                </li>
              ))}
            </ul>
          ) : null}
        </AlertCard>
      ) : null}
      <ListState query={query} empty={t("statement.ready.empty")} page={page} onPage={setPage}>
        {open.length > 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex min-h-11 items-center gap-2 text-sm font-medium text-fg">
              <Checkbox
                checked={picked.length === open.length ? true : picked.length > 0 ? "indeterminate" : false}
                onCheckedChange={(on) => {
                  toggle(
                    open.map((m) => m.payment.id),
                    on === true,
                  );
                }}
                data-testid="select-all"
              />
              {t("statement.ready.selectAll")}
            </label>
            <Button
              disabled={picked.length === 0}
              onClick={() => {
                setAsking(true);
              }}
              data-testid="confirm-selected"
            >
              <BadgeCheck aria-hidden="true" />
              {t("statement.ready.confirm", { count: picked.length })}
            </Button>
          </div>
        ) : null}
        <ul className="flex flex-col gap-3">
          {items.map((m) => {
            const id = m.payment.id;
            const selectable = open.includes(m);
            return (
              <li key={id} className="card-surface p-4" data-testid="statement-match">
                <div className="flex items-start gap-3">
                  {canConfirm ? (
                    <Checkbox
                      className="mt-0.5"
                      aria-label={t("statement.ready.select", { number: m.payment.number })}
                      disabled={!selectable}
                      checked={selectable && chosen.has(id)}
                      onCheckedChange={(on) => {
                        toggle([id], on === true);
                      }}
                    />
                  ) : null}
                  <div className="flex min-w-0 flex-1 flex-col gap-2">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <Claim match={m} className={TEXT_BESIDE} />
                      <MoneyText value={m.payment.amount} />
                    </div>
                    {m.candidates.map((c) => (
                      <div key={c.id} className="rounded-control bg-subtle px-3 py-2">
                        <Deposit deposit={c} />
                      </div>
                    ))}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </ListState>
      <NoteDialog
        open={asking}
        onOpenChange={setAsking}
        title={t("statement.ready.dialogTitle", { count: picked.length })}
        description={t("statement.ready.dialogText")}
        label={t("transfers.checked")}
        confirmLabel={t("statement.ready.confirm", { count: picked.length })}
        testId="confirm-selection-dialog"
        noteMax={500}
        onSubmit={async (note) => {
          const numbers = new Map(picked.map((m) => [m.payment.id, m.payment.number]));
          const outcome = await confirm.mutateAsync({
            items: picked.flatMap((m) =>
              m.candidates[0] ? [{ payment_id: m.payment.id, deposit_id: m.candidates[0].id }] : [],
            ),
            note,
          });
          setChosen(new Set());
          setResult({ outcome, numbers });
        }}
      />
    </div>
  );
}

/** Something fits but not exactly: a person compares and confirms one, or leaves it. */
export function ReviewList({ bank }: { bank: string }) {
  const { t } = useTranslation("cashier");
  const canConfirm = usePermission("payments.confirm_transfer");
  const [page, setPage] = useState(1);
  const query = useStatementMatches(bank, "review", page, true);
  const confirm = useConfirmWithDeposit();
  const [asking, setAsking] = useState<{ match: StatementMatch; deposit: MatchCandidate } | null>(null);

  return (
    <>
      <ListState query={query} empty={t("statement.review.empty")} page={page} onPage={setPage}>
        <ul className="flex flex-col gap-3">
          {(query.data?.items ?? []).map((m) => (
            <li
              key={m.payment.id}
              className="card-surface flex flex-col gap-3 p-4"
              data-testid="statement-match"
              data-grade={m.grade}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <Claim match={m} className={TEXT_BESIDE} />
                <MoneyText value={m.payment.amount} />
              </div>
              <p className="text-sm font-medium text-warning-fg">
                {m.payment.verification === "confirmed"
                  ? t("statement.grades.confirmedDiffers")
                  : t(`statement.grades.${m.grade}`)}
              </p>
              <ul className="flex flex-col gap-2">
                {m.candidates.map((c) => (
                  <li
                    key={c.id}
                    className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 rounded-control bg-subtle px-3 py-2"
                  >
                    <Deposit deposit={c} className={TEXT_BESIDE}>
                      <Fits candidate={c} />
                    </Deposit>
                    <span className="flex flex-wrap items-center gap-3">
                      <MoneyText value={c.amount} className={cn(!c.amount_matches && "text-danger-fg")} />
                      {canConfirm && c.amount_matches && m.payment.verification === "pending" && !m.self_recorded ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setAsking({ match: m, deposit: c });
                          }}
                        >
                          {t("statement.review.confirm")}
                        </Button>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </ListState>
      <NoteDialog
        open={asking !== null}
        onOpenChange={(o) => {
          if (!o) setAsking(null);
        }}
        title={t("transfers.confirmTitle", { number: asking?.match.payment.number ?? "" })}
        description={t("statement.review.dialogText")}
        label={t("transfers.checked")}
        confirmLabel={t("transfers.confirm")}
        testId="confirm-deposit-dialog"
        noteMax={500}
        onSubmit={(note) =>
          confirm.mutateAsync({
            paymentId: asking?.match.payment.id ?? 0,
            depositId: asking?.deposit.id ?? 0,
            note,
          })
        }
      >
        {asking ? (
          <div className="flex flex-wrap items-start justify-between gap-2 rounded-control bg-subtle px-3 py-2">
            <Deposit deposit={asking.deposit} className={TEXT_BESIDE} />
            <MoneyText value={asking.deposit.amount} />
          </div>
        ) : null}
      </NoteDialog>
    </>
  );
}

/** What of the claim the deposit agrees with. */
function Fits({ candidate }: { candidate: MatchCandidate }) {
  const { t } = useTranslation("cashier");
  return (
    <>
      <Badge variant={candidate.reference_matches ? "success" : "warning"}>
        {t(candidate.reference_matches ? "statement.fits.reference" : "statement.fits.noReference")}
      </Badge>
      {candidate.amount_matches ? null : <Badge variant="danger">{t("statement.fits.otherAmount")}</Badge>}
      {candidate.days_apart > 0 ? (
        <Badge variant="neutral">{t("statement.fits.days", { count: candidate.days_apart })}</Badge>
      ) : null}
    </>
  );
}

/** Claims without a deposit: ``missing`` on covered days, ``uncovered`` on days nobody knows. */
export function ClaimList({ bank, which }: { bank: string; which: "missing" | "uncovered" }) {
  const { t } = useTranslation("cashier");
  const [page, setPage] = useState(1);
  const query = useStatementMatches(bank, which, page, true);
  return (
    <ListState query={query} empty={t(`statement.${which}.empty`)} page={page} onPage={setPage}>
      <ul className="flex flex-col gap-3">
        {(query.data?.items ?? []).map((m) => (
          <li
            key={m.payment.id}
            className="card-surface flex flex-wrap items-start justify-between gap-2 p-4"
            data-testid="statement-match"
          >
            <span className={cn("flex flex-col gap-1", TEXT_BESIDE)}>
              <Claim match={m} />
              {m.covered ? (
                <span className="text-sm text-muted">
                  {t("statement.missing.covered")} <Period from={m.covered.period_from} to={m.covered.period_to} />
                </span>
              ) : null}
              {m.near_edge ? (
                <span className="text-sm font-medium text-warning-fg">{t("statement.missing.nearEdge")}</span>
              ) : null}
            </span>
            <MoneyText value={m.payment.amount} />
          </li>
        ))}
      </ul>
    </ListState>
  );
}

export function UnclaimedList({ bank }: { bank: string }) {
  const { t } = useTranslation("cashier");
  const [page, setPage] = useState(1);
  const query = useUnclaimedDeposits(bank, page, true);
  return (
    <ListState query={query} empty={t("statement.unclaimed.empty")} page={page} onPage={setPage}>
      <ul className="flex flex-col gap-3">
        {(query.data?.items ?? []).map((d) => (
          <li
            key={d.id}
            className="card-surface flex flex-wrap items-start justify-between gap-2 p-4"
            data-testid="unclaimed-deposit"
          >
            <span className={cn("flex flex-col gap-1", TEXT_BESIDE)}>
              <Deposit deposit={d} />
              {d.payments.map((p) => (
                <span key={p.payment_id} className="flex flex-wrap items-center gap-2 text-sm">
                  {t(`statement.unclaimed.by.${p.by}`)} <bdi className="num">{p.number}</bdi>
                  <StatusBadge
                    status={p.verification === "pending" ? "pending_verification" : p.verification}
                    size="sm"
                  />
                </span>
              ))}
            </span>
            <MoneyText value={d.amount} />
          </li>
        ))}
      </ul>
    </ListState>
  );
}

/** The files loaded for the bank; one loaded by mistake is taken back with a reason. */
export function StatementFiles({ bank }: { bank: string }) {
  const { t } = useTranslation("cashier");
  const names = useNames();
  const [page, setPage] = useState(1);
  const query = useBankStatements(bank, page, true);
  const remove = useRemoveStatement();
  const [removing, setRemoving] = useState<BankStatement | null>(null);
  return (
    <>
      <ListState query={query} empty={t("statement.files.empty")} page={page} onPage={setPage}>
        <ul className="flex flex-col gap-3">
          {(query.data?.items ?? []).map((s) => (
            <li
              key={s.id}
              className="card-surface flex flex-wrap items-start justify-between gap-3 p-4 text-sm"
              data-testid="statement-file"
            >
              <span className={cn("flex flex-col gap-1", TEXT_BESIDE)}>
                <span className="flex flex-wrap items-center gap-2 font-semibold text-fg">
                  <FileSpreadsheet className="size-4 shrink-0 text-muted" aria-hidden="true" />
                  {t("statement.files.number", { id: s.id })}
                  {s.removed_at ? <Badge variant="neutral">{t("statement.files.removed")}</Badge> : null}
                </span>
                <span>
                  <Period from={s.period_from} to={s.period_to} />
                </span>
                <span className="break-all text-muted">
                  <bdi>{s.original_filename}</bdi>
                </span>
                <span className="text-muted">
                  {t("statement.files.counts", {
                    incoming: s.incoming_rows,
                    added: s.new_rows,
                    confirmed: s.confirmed_payments,
                  })}
                </span>
                <span className="text-muted">
                  {names.user(s.loaded_by)} · <DateText value={s.loaded_at} format="datetime" />
                </span>
                {s.removed_at ? (
                  <span className="text-muted">
                    {t("statement.files.removedBy", { name: names.user(s.removed_by), reason: s.remove_reason })}
                  </span>
                ) : null}
                {s.unread_rows.length > 0 && !s.removed_at ? (
                  <span className="text-warning-fg">
                    {t("statement.upload.unreadTitle", { count: s.unread_rows.length })}
                    <UnreadRows rows={s.unread_rows} />
                  </span>
                ) : null}
              </span>
              {!s.removed_at && s.confirmed_payments === 0 ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setRemoving(s);
                  }}
                >
                  <Trash2 aria-hidden="true" />
                  {t("statement.files.remove")}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      </ListState>
      <NoteDialog
        open={removing !== null}
        onOpenChange={(o) => {
          if (!o) setRemoving(null);
        }}
        title={t("statement.files.removeTitle", { id: removing?.id ?? 0 })}
        description={t("statement.files.removeText")}
        label={t("statement.files.reason")}
        confirmLabel={t("statement.files.remove")}
        destructive
        testId="remove-statement-dialog"
        noteMax={300}
        onSubmit={(reason) => remove.mutateAsync({ statementId: removing?.id ?? 0, reason })}
      />
    </>
  );
}

export function Period({ from, to }: { from: string; to: string }) {
  const { t } = useTranslation("cashier");
  return (
    <span className="inline-flex flex-wrap gap-x-1.5 text-fg">
      <DateText value={from} format="date" />
      <span>{t("statement.to")}</span>
      <DateText value={to} format="date" />
    </span>
  );
}
