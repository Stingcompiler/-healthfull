import { Link, useNavigate, useParams } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { BadgeCheck, FileSpreadsheet, Printer, RefreshCw, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Can } from "@/components/Can";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DataTable } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { StatementPayments } from "@/features/payables/components/StatementPayments";
import { useTranslateError } from "@/lib/api/translate-error";

import {
  exportUrl,
  PAGE_SIZE,
  useApproveStatement,
  useDiscardStatement,
  usePrepareStatements,
  useStatement,
  useStatementLines,
  type Scope,
} from "../api";
import { MonthText } from "../components/MonthStepper";
import { ShareValue, StatementBadge } from "../components/Terms";
import { useShareNames } from "../lib/names";
import type { ShareByService, ShareLine, ShareStatementDetail } from "../types";

/** One doctor's statement of one month: what was earned, on which services, and what is due. */
export function StatementPage({ scope }: { scope: Scope }) {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const translateError = useTranslateError();
  const { statementId } = useParams({ strict: false });
  const id = Number(statementId);
  const data = useStatement(scope, id);
  if (data.isPending)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  if (data.isError)
    return (
      <AlertCard variant="danger" title={t("errors:title")}>
        {translateError(data.error)}
      </AlertCard>
    );
  return <Statement key={id} scope={scope} statement={data.data} />;
}

function Statement({ scope, statement: s }: { scope: Scope; statement: ShareStatementDetail }) {
  const { t } = useTranslation("doctorshares");
  const names = useShareNames();
  const params = { statementId: String(s.id) };
  const draft = s.status === "draft";
  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="statement">
      <PageHeader
        eyebrow={
          scope === "mine" ? (
            <Link to="/my-statements" className="hover:underline">
              {t("mine.title")}
            </Link>
          ) : (
            <Link to="/doctor-shares" search={{ month: s.period_start }} className="hover:underline">
              {t("title")}
            </Link>
          )
        }
        title={names.name(s.doctor)}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            <MonthText month={s.period_start} />
            <StatementBadge status={s.status} />
            {s.number ? (
              <bdi className="num" data-testid="statement-number">
                {s.number}
              </bdi>
            ) : null}
          </span>
        }
        actions={
          <>
            {scope === "all" ? (
              <Button asChild variant="outline">
                <a href={exportUrl(s.id, names.language)} download data-testid="statement-export">
                  <FileSpreadsheet aria-hidden="true" />
                  {t("statement.export")}
                </a>
              </Button>
            ) : null}
            <Button asChild variant="outline">
              {scope === "mine" ? (
                <Link to="/my-statements/$statementId/print" params={params}>
                  <Printer aria-hidden="true" />
                  {t("statement.print")}
                </Link>
              ) : (
                <Link to="/doctor-shares/$statementId/print" params={params} data-testid="statement-print-link">
                  <Printer aria-hidden="true" />
                  {t("statement.print")}
                </Link>
              )}
            </Button>
            {draft ? <DraftActions statement={s} /> : null}
          </>
        }
      />
      {draft && !s.month_over ? (
        <AlertCard variant="info" title={t("statement.monthOpen")}>
          {t("statement.monthOpenHint")}
        </AlertCard>
      ) : null}
      {draft && s.is_own ? (
        <AlertCard variant="info" title={t("statement.own")}>
          {t("statement.ownHint")}
        </AlertCard>
      ) : null}
      <AmountTiles
        testId="statement-totals"
        tiles={[
          { key: "shares", label: t("statement.shares"), value: s.lines_total },
          { key: "carried", label: t("statement.carriedIn"), value: s.carried_in },
          { key: "due", label: t("statement.due"), value: s.amount_due, strong: true },
        ]}
      />
      {s.carried_out !== "0.00" ? (
        <AlertCard variant="warning" title={t("statement.carriedOut")}>
          <MoneyText value={s.carried_out} className="font-semibold" /> {t("statement.carriedOutHint")}
        </AlertCard>
      ) : null}
      {s.changes.lines > 0 ? (
        <p className="text-sm text-muted" data-testid="statement-changes">
          {t("statement.changes", { count: s.changes.lines })} {t("statement.added")}{" "}
          <MoneyText value={s.changes.added} className="text-fg" />, {t("statement.takenBack")}{" "}
          <MoneyText value={s.changes.taken_back} className="text-fg" />.
        </p>
      ) : null}
      {s.waiting_count > 0 ? (
        <p className="text-sm text-muted">{t("statement.waiting", { count: s.waiting_count })}</p>
      ) : null}
      {scope === "all" && !draft && s.amount_due !== "0.00" ? <StatementPayments statementId={s.id} /> : null}
      <ByService rows={s.by_service} />
      <Lines scope={scope} statementId={s.id} />
      <p className="text-sm text-muted">
        {t("statement.preparedBy", { name: names.person(s.prepared_by) })}{" "}
        <DateText value={s.prepared_at} format="datetime" />
        {s.approved_by && s.approved_at ? (
          <>
            {" · "}
            {t("statement.approvedBy", { name: names.person(s.approved_by) })}{" "}
            <DateText value={s.approved_at} format="datetime" />
          </>
        ) : null}
      </p>
    </div>
  );
}

function DraftActions({ statement: s }: { statement: ShareStatementDetail }) {
  const { t } = useTranslation("doctorshares");
  const navigate = useNavigate();
  const names = useShareNames();
  const prepare = usePrepareStatements();
  const approve = useApproveStatement();
  const discard = useDiscardStatement();
  const [approving, setApproving] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  return (
    <>
      <Can permission="doctor_shares.prepare">
        <Button
          variant="outline"
          onClick={() => {
            setDiscarding(true);
          }}
          data-testid="statement-discard"
        >
          <Trash2 aria-hidden="true" />
          {t("statement.discard")}
        </Button>
        <Button
          variant="outline"
          loading={prepare.isPending}
          onClick={() => {
            prepare.mutate({ month: s.period_start, doctorId: s.doctor.id });
          }}
        >
          <RefreshCw aria-hidden="true" />
          {t("statement.refresh")}
        </Button>
      </Can>
      {s.month_over && !s.is_own ? (
        <Can permission="doctor_shares.approve">
          <Button
            data-testid="statement-approve"
            onClick={() => {
              setApproving(true);
            }}
          >
            <BadgeCheck aria-hidden="true" />
            {t("statement.approve")}
          </Button>
        </Can>
      ) : null}
      <ConfirmDialog
        open={approving}
        onOpenChange={setApproving}
        title={t("statement.approveTitle", { doctor: names.name(s.doctor) })}
        description={t("statement.approveHint")}
        confirmLabel={t("statement.approve")}
        onConfirm={async () => {
          await approve.mutateAsync({ statementId: s.id, seenNet: s.net });
        }}
      >
        <p className="flex items-baseline justify-between gap-2 rounded-control border border-border p-3">
          <span className="text-sm text-muted">{t("statement.due")}</span>
          <MoneyText value={s.amount_due} className="font-bold" />
        </p>
      </ConfirmDialog>
      <ConfirmDialog
        open={discarding}
        onOpenChange={setDiscarding}
        destructive
        title={t("statement.discardTitle")}
        description={t("statement.discardHint")}
        confirmLabel={t("statement.discard")}
        onConfirm={async () => {
          await discard.mutateAsync(s.id);
          void navigate({ to: "/doctor-shares", search: { month: s.period_start } });
        }}
      />
    </>
  );
}

function ByService({ rows }: { rows: readonly ShareByService[] }) {
  const { t } = useTranslation("doctorshares");
  const names = useShareNames();
  const columns = useMemo<ColumnDef<ShareByService>[]>(
    () => [
      {
        id: "service",
        header: t("statement.columns.service"),
        meta: { label: t("statement.columns.service"), className: "whitespace-normal" },
        cell: ({ row }) => names.name(row.original.service),
      },
      {
        id: "units",
        header: t("statement.columns.units"),
        meta: { label: t("statement.columns.units"), align: "end" },
        cell: ({ row }) => <span className="num">{row.original.units}</span>,
      },
      {
        id: "base",
        header: t("statement.columns.base"),
        meta: { label: t("statement.columns.base"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.base_amount} currency={false} />,
      },
      {
        id: "center",
        header: t("statement.columns.center"),
        meta: { label: t("statement.columns.center"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.center_amount} currency={false} />,
      },
      {
        id: "share",
        header: t("statement.columns.share"),
        meta: { label: t("statement.columns.share"), align: "end" },
        cell: ({ row }) => (
          <MoneyText value={row.original.share} currency={false} toneNegative className="font-semibold" />
        ),
      },
    ],
    [t, names],
  );
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">{t("statement.byService")}</h2>
      <DataTable
        columns={columns}
        data={rows}
        getRowId={(r) => String(r.service.id)}
        caption={t("statement.byService")}
        minTableWidth={620}
        renderCard={(r) => (
          <div className="card-surface flex items-start justify-between gap-3 p-4" data-testid="service-row">
            <span className="flex min-w-0 flex-col">
              <span className="font-semibold">{names.name(r.service)}</span>
              <span className="text-sm text-muted">
                <span className="num">{r.units}</span> × · <MoneyText value={r.base_amount} currency={false} />
              </span>
            </span>
            <MoneyText value={r.share} currency={false} toneNegative className="font-semibold" />
          </div>
        )}
      />
    </section>
  );
}

function Lines({ scope, statementId }: { scope: Scope; statementId: number }) {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const [page, setPage] = useState(1);
  const lines = useStatementLines(scope, statementId, page);
  const columns = useMemo<ColumnDef<ShareLine>[]>(
    () => [
      {
        id: "service",
        header: t("statement.columns.service"),
        meta: { label: t("statement.columns.service"), className: "whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col items-start">
            <span>{names.name(row.original.service)}</span>
            <ChangeOf line={row.original} />
          </span>
        ),
      },
      {
        id: "patient",
        header: t("statement.columns.patient"),
        meta: { label: t("statement.columns.patient"), className: "whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col items-start">
            <span>{names.person(row.original.patient)}</span>
            <bdi className="num text-xs text-muted">{row.original.invoice_number}</bdi>
          </span>
        ),
      },
      {
        id: "performed",
        header: t("statement.columns.performed"),
        meta: { label: t("statement.columns.performed") },
        cell: ({ row }) => <DateText value={row.original.performed_on} />,
      },
      {
        id: "base",
        header: t("statement.columns.base"),
        meta: { label: t("statement.columns.base"), align: "end" },
        cell: ({ row }) => (
          <span className="flex flex-col items-end">
            <MoneyText value={row.original.base_amount} currency={false} />
            {row.original.base_amount !== row.original.net_amount ? (
              <span className="text-xs text-muted">
                {t("statement.ofNet")} <MoneyText value={row.original.net_amount} currency={false} />
              </span>
            ) : null}
          </span>
        ),
      },
      {
        id: "rule",
        header: t("statement.columns.rule"),
        meta: { label: t("statement.columns.rule") },
        cell: ({ row }) => (
          <span className="flex flex-col items-start">
            <ShareValue terms={row.original} />
            <span className="text-xs text-muted">{t(`basis.${row.original.basis}`)}</span>
          </span>
        ),
      },
      {
        id: "share",
        header: t("statement.columns.share"),
        meta: { label: t("statement.columns.share"), align: "end" },
        cell: ({ row }) => (
          <MoneyText value={row.original.share} currency={false} toneNegative className="font-semibold" />
        ),
      },
    ],
    [t, names],
  );
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">{t("statement.lines")}</h2>
      {lines.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(lines.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={lines.data?.items ?? []}
          loading={lines.isPending}
          getRowId={(r) => String(r.id)}
          caption={t("statement.lines")}
          serverPagination={{
            page,
            pageSize: PAGE_SIZE,
            count: lines.data?.count ?? 0,
            onPageChange: setPage,
          }}
          minTableWidth={820}
          renderCard={(r) => (
            <div className="card-surface flex flex-col gap-1 p-4" data-testid="statement-line">
              <div className="flex items-start justify-between gap-3">
                <span className="font-semibold">{names.name(r.service)}</span>
                <MoneyText value={r.share} currency={false} toneNegative className="font-semibold" />
              </div>
              <span className="text-sm">
                {names.person(r.patient)} · <DateText value={r.performed_on} />
              </span>
              <span className="text-sm text-muted">
                <ShareValue terms={r} /> · <MoneyText value={r.base_amount} currency={false} />
              </span>
              <ChangeOf line={r} />
            </div>
          )}
        />
      )}
    </section>
  );
}

/** A later change of a share an earlier statement gave names that statement. */
function ChangeOf({ line }: { line: ShareLine }) {
  const { t } = useTranslation("doctorshares");
  if (!line.original_statement) return null;
  return (
    <span className="text-xs text-warning-fg" data-testid="line-change">
      {t("statement.changeOf")} <bdi className="num">{line.original_statement}</bdi>
    </span>
  );
}
