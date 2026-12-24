import { useNavigate, useSearch } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { UserRoundCheck, UserRoundSearch } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DataTable } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { centerToday } from "@/features/patients/lib";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { PAGE_SIZE, useUnassigned } from "../api";
import { AssignDialog } from "../components/AssignDialog";
import { MonthStepper } from "../components/MonthStepper";
import { SharesNav } from "../components/SharesNav";
import { monthOf, type MonthSearch } from "../lib/months";
import { useShareNames } from "../lib/names";
import { SHARE_KINDS, type ShareKind, type ShareUnassigned } from "../types";

const ALL = "all";

/**
 * Performed work no record names a doctor for (a nurse pressed "done"). A person says which
 * doctor performed it; until then it earns nobody a share.
 */
export function UnassignedPage() {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const navigate = useNavigate();
  const canAssign = usePermission("doctor_shares.prepare");
  const search: MonthSearch = useSearch({ strict: false });
  const month = search.month ?? monthOf(centerToday());
  const [kind, setKind] = useState<ShareKind | typeof ALL>(ALL);
  const [page, setPage] = useState(1);
  const [chosen, setChosen] = useState<ReadonlySet<number>>(new Set());
  const [assigning, setAssigning] = useState(false);
  const lines = useUnassigned({ month, kind: kind === ALL ? undefined : kind, page });
  const items = lines.data?.items ?? [];
  const allChosen = items.length > 0 && items.every((r) => chosen.has(r.id));

  /** Another page or filter shows other rows: nothing stays chosen out of sight. */
  const show = (change: () => void) => {
    setChosen(new Set());
    change();
  };

  const columns = useMemo<ColumnDef<ShareUnassigned>[]>(
    () => [
      ...(canAssign
        ? [
            {
              id: "choose",
              header: () => <span className="sr-only">{t("unassigned.choose")}</span>,
              meta: { label: t("unassigned.choose") },
              cell: ({ row }) => (
                <ChooseBox
                  row={row.original}
                  chosen={chosen}
                  onChange={setChosen}
                  name={names.name(row.original.service)}
                />
              ),
            } satisfies ColumnDef<ShareUnassigned>,
          ]
        : []),
      {
        id: "service",
        header: t("unassigned.columns.service"),
        meta: { label: t("unassigned.columns.service"), className: "whitespace-normal" },
        cell: ({ row }) => names.name(row.original.service),
      },
      {
        id: "patient",
        header: t("unassigned.columns.patient"),
        meta: { label: t("unassigned.columns.patient"), className: "whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col items-start">
            <span>{names.person(row.original.patient)}</span>
            <bdi className="num text-xs text-muted">{row.original.patient.file_no}</bdi>
          </span>
        ),
      },
      {
        id: "performed",
        header: t("unassigned.columns.performed"),
        meta: { label: t("unassigned.columns.performed") },
        cell: ({ row }) => (
          <span className="flex flex-col items-start">
            <DateText value={row.original.performed_at} format="datetime" />
            <span className="text-xs text-muted">{names.person(row.original.performed_by)}</span>
          </span>
        ),
      },
      {
        id: "ordered",
        header: t("unassigned.columns.ordered"),
        meta: { label: t("unassigned.columns.ordered"), className: "whitespace-normal" },
        cell: ({ row }) => names.person(row.original.ordered_by),
      },
    ],
    [t, names, canAssign, chosen],
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("unassigned.title")} description={t("unassigned.description")} />
      <SharesNav />
      <div className="flex flex-col gap-3 md:flex-row md:items-center">
        <MonthStepper
          month={month}
          onChange={(next) => {
            show(() => {
              setPage(1);
              void navigate({ to: "/doctor-shares/unassigned", search: { month: next } });
            });
          }}
        />
        <Select
          value={kind}
          onValueChange={(v) => {
            show(() => {
              setPage(1);
              setKind(v as ShareKind | typeof ALL);
            });
          }}
        >
          <SelectTrigger className="h-11 w-full md:h-10 md:w-56" aria-label={t("rules.kind")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>{t("unassigned.allKinds")}</SelectItem>
            {SHARE_KINDS.map((k) => (
              <SelectItem key={k} value={k}>
                {t(`kind.${k}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {canAssign && items.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            data-testid="choose-page"
            onClick={() => {
              setChosen(allChosen ? new Set() : new Set(items.map((r) => r.id)));
            }}
          >
            {allChosen ? t("unassigned.chooseNone") : t("unassigned.choosePage")}
          </Button>
          <Button
            disabled={chosen.size === 0}
            data-testid="assign"
            onClick={() => {
              setAssigning(true);
            }}
          >
            <UserRoundCheck aria-hidden="true" />
            {t("unassigned.assign", { count: chosen.size })}
          </Button>
        </div>
      ) : null}
      {lines.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(lines.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={items}
          loading={lines.isPending}
          getRowId={(r) => String(r.id)}
          caption={t("unassigned.title")}
          serverPagination={{
            page,
            pageSize: PAGE_SIZE,
            count: lines.data?.count ?? 0,
            onPageChange: (next) => {
              show(() => {
                setPage(next);
              });
            },
          }}
          minTableWidth={820}
          emptyState={
            <EmptyState
              bare
              size="compact"
              icon={<UserRoundSearch />}
              title={t("unassigned.empty")}
              description={t("unassigned.emptyHint")}
            />
          }
          renderCard={(r) => (
            <div className="card-surface flex items-start gap-3 p-4" data-testid="unassigned-row">
              {canAssign ? (
                <ChooseBox row={r} chosen={chosen} onChange={setChosen} name={names.name(r.service)} />
              ) : null}
              <div className="flex min-w-0 flex-col gap-1">
                <span className="font-semibold">{names.name(r.service)}</span>
                <span className="text-sm">
                  {names.person(r.patient)} <bdi className="num text-muted">{r.patient.file_no}</bdi>
                </span>
                <span className="text-sm text-muted">
                  <DateText value={r.performed_at} format="datetime" /> · {names.person(r.performed_by)}
                </span>
                <span className="text-sm text-muted">
                  {t("unassigned.columns.ordered")}: {names.person(r.ordered_by)}
                </span>
              </div>
            </div>
          )}
        />
      )}
      <AssignDialog
        lineIds={[...chosen]}
        open={assigning}
        onOpenChange={setAssigning}
        onDone={() => {
          show(() => {
            setPage(1);
          });
        }}
      />
    </div>
  );
}

function ChooseBox({
  row,
  name,
  chosen,
  onChange,
}: {
  row: ShareUnassigned;
  name: string;
  chosen: ReadonlySet<number>;
  onChange: (next: ReadonlySet<number>) => void;
}) {
  const { t } = useTranslation("doctorshares");
  return (
    <Checkbox
      aria-label={t("unassigned.chooseOne", { service: name, visit: row.visit_number })}
      data-testid="choose-line"
      checked={chosen.has(row.id)}
      onCheckedChange={(on) => {
        const next = new Set(chosen);
        if (on === true) next.add(row.id);
        else next.delete(row.id);
        onChange(next);
      }}
    />
  );
}
