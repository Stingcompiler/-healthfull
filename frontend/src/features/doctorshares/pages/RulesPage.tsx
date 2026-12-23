import type { ColumnDef } from "@tanstack/react-table";
import { CalendarX2, PencilLine, Plus, Scale, Trash2 } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DataTable, type DataTableRowAction } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { centerToday } from "@/features/patients/lib";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { useCancelRule, useEndRule, useShareRules } from "../api";
import { RuleDialog } from "../components/RuleDialog";
import { SharesNav } from "../components/SharesNav";
import { RuleStateBadge, ShareValue } from "../components/Terms";
import { useShareNames } from "../lib/names";
import type { ShareRule } from "../types";

/** The days a rule covers. */
function RuleDays({ rule }: { rule: ShareRule }) {
  const { t } = useTranslation("doctorshares");
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1 text-sm">
      <span>{t("rules.from")}</span>
      <DateText value={rule.starts_on} />
      {rule.ends_on ? (
        <>
          <span>{t("rules.to")}</span>
          <DateText value={rule.ends_on} />
        </>
      ) : null}
    </span>
  );
}

/** Dated share rules: in force, to come and ended (FEATURES 5.14). */
export function RulesPage() {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const canManage = usePermission("doctor_shares.manage_rules");
  const rules = useShareRules();
  const end = useEndRule();
  const cancel = useCancelRule();
  const [adding, setAdding] = useState(false);
  const [changing, setChanging] = useState<ShareRule | null>(null);
  const [ending, setEnding] = useState<ShareRule | null>(null);
  const [cancelling, setCancelling] = useState<ShareRule | null>(null);
  const [lastDay, setLastDay] = useState(centerToday());
  const lastDayId = useId();

  const actions = (rule: ShareRule): DataTableRowAction[] => {
    if (!canManage || rule.state === "ended") return [];
    if (rule.state === "upcoming")
      return [
        {
          label: t("rules.cancel"),
          icon: <Trash2 />,
          destructive: true,
          onSelect: () => {
            setCancelling(rule);
          },
        },
      ];
    return [
      {
        label: t("rules.change"),
        icon: <PencilLine />,
        onSelect: () => {
          setChanging(rule);
        },
      },
      {
        label: t("rules.end"),
        icon: <CalendarX2 />,
        onSelect: () => {
          setLastDay(centerToday());
          setEnding(rule);
        },
      },
    ];
  };

  const columns = useMemo<ColumnDef<ShareRule>[]>(() => {
    const services = (rule: ShareRule) =>
      rule.service ? names.name(rule.service) : t(`rules.allOf.${rule.service_kind}`);
    return [
      {
        id: "doctor",
        header: t("rules.doctor"),
        meta: { label: t("rules.doctor"), className: "whitespace-normal" },
        cell: ({ row }) => (row.original.doctor ? names.name(row.original.doctor) : t("rules.allDoctors")),
      },
      {
        id: "services",
        header: t("rules.services"),
        meta: { label: t("rules.services"), className: "whitespace-normal" },
        cell: ({ row }) => services(row.original),
      },
      {
        id: "share",
        header: t("rules.share"),
        meta: { label: t("rules.share") },
        cell: ({ row }) => <ShareValue terms={row.original} />,
      },
      {
        id: "basis",
        header: t("rules.basis"),
        meta: { label: t("rules.basis") },
        cell: ({ row }) => t(`basis.${row.original.basis}`),
      },
      {
        id: "days",
        header: t("rules.days"),
        meta: { label: t("rules.days") },
        cell: ({ row }) => <RuleDays rule={row.original} />,
      },
      {
        id: "state",
        header: t("rules.stateColumn"),
        meta: { label: t("rules.stateColumn") },
        cell: ({ row }) => <RuleStateBadge state={row.original.state} />,
      },
    ];
  }, [t, names]);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("rules.title")}
        description={t("rules.description")}
        actions={
          canManage ? (
            <Button
              data-testid="add-rule"
              onClick={() => {
                setAdding(true);
              }}
            >
              <Plus aria-hidden="true" />
              {t("rules.add")}
            </Button>
          ) : null
        }
      />
      <SharesNav />
      {rules.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(rules.error)}
        </AlertCard>
      ) : (
        <>
          <DataTable
            columns={columns}
            data={rules.data ?? []}
            loading={rules.isPending}
            getRowId={(r) => String(r.id)}
            caption={t("rules.title")}
            rowActions={actions}
            minTableWidth={860}
            emptyState={
              <EmptyState
                bare
                size="compact"
                icon={<Scale />}
                title={t("rules.empty")}
                description={t("rules.emptyHint")}
              />
            }
            renderCard={(r, ctx) => (
              <div className="card-surface flex flex-col gap-2 p-4" data-testid="rule-row">
                <div className="flex items-start justify-between gap-2">
                  <span className="flex min-w-0 flex-col">
                    <span className="font-semibold">{r.doctor ? names.name(r.doctor) : t("rules.allDoctors")}</span>
                    <span className="text-sm">
                      {r.service ? names.name(r.service) : t(`rules.allOf.${r.service_kind}`)}
                    </span>
                  </span>
                  {ctx.actions}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <ShareValue terms={r} />
                  <RuleStateBadge state={r.state} />
                </div>
                <span className="text-sm text-muted">{t(`basis.${r.basis}`)}</span>
                <RuleDays rule={r} />
              </div>
            )}
          />
          <p className="text-sm text-muted">{t("rules.precedence")}</p>
        </>
      )}
      <RuleDialog
        open={adding || changing !== null}
        replacing={changing}
        onOpenChange={(open) => {
          if (open) return;
          setAdding(false);
          setChanging(null);
        }}
      />
      <ConfirmDialog
        open={ending !== null}
        onOpenChange={(open) => {
          if (!open) setEnding(null);
        }}
        title={t("rules.endTitle")}
        description={t("rules.endHint")}
        confirmLabel={t("rules.end")}
        onConfirm={async () => {
          if (ending) await end.mutateAsync({ ruleId: ending.id, lastDay });
        }}
      >
        <div className="grid gap-1.5">
          <Label htmlFor={lastDayId}>{t("rules.lastDay")}</Label>
          <Input
            id={lastDayId}
            type="date"
            dir="ltr"
            min={centerToday()}
            value={lastDay}
            onChange={(e) => {
              setLastDay(e.target.value);
            }}
          />
        </div>
      </ConfirmDialog>
      <ConfirmDialog
        open={cancelling !== null}
        onOpenChange={(open) => {
          if (!open) setCancelling(null);
        }}
        destructive
        title={t("rules.cancelTitle")}
        description={t("rules.cancelHint")}
        confirmLabel={t("rules.cancel")}
        onConfirm={async () => {
          if (cancelling) await cancel.mutateAsync(cancelling.id);
        }}
      />
    </div>
  );
}
