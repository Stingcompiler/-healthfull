import { zodResolver } from "@hookform/resolvers/zod";
import type { ColumnDef } from "@tanstack/react-table";
import { PencilLine, Plus, Tags } from "lucide-react";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { DataTable } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { SwitchField, TextField } from "@/components/form";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FormDialog } from "@/features/admin/components/FormDialog";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";
import { requiredString } from "@/lib/validation";

import { useExpenseCategories, useSaveCategory } from "../api";
import { PayablesNav } from "../components/PayablesNav";
import type { PayableCategory } from "../types";

const schema = z.object({ name_ar: requiredString.max(120), name_en: requiredString.max(120), active: z.boolean() });
type Values = z.infer<typeof schema>;

function CategoryDialog({ category, onClose }: { category: PayableCategory | null; onClose: () => void }) {
  const { t } = useTranslation("payables");
  const save = useSaveCategory();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name_ar: category?.name_ar ?? "",
      name_en: category?.name_en ?? "",
      active: category?.active ?? true,
    },
  });
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t(category ? "categories.edit" : "categories.add")}
      description={t("categories.hint")}
      form={form}
      error={error}
      onSubmit={async (v) => {
        setError(null);
        try {
          await save.mutateAsync({ id: category?.id ?? null, ...v });
          onClose();
        } catch (e) {
          setError(e);
        }
      }}
    >
      <TextField control={form.control} name="name_ar" label={t("categories.nameAr")} dir="rtl" required />
      <TextField control={form.control} name="name_en" label={t("categories.nameEn")} dir="ltr" required />
      {category ? (
        <SwitchField
          control={form.control}
          name="active"
          label={t("categories.active")}
          description={t("categories.activeHint")}
        />
      ) : null}
    </FormDialog>
  );
}

/** The headings expenses are recorded under. One in use is never deleted, only stopped. */
export function CategoriesPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const canManage = usePermission("payables.manage");
  const data = useExpenseCategories();
  const [editing, setEditing] = useState<PayableCategory | "new" | null>(null);

  const columns = useMemo<ColumnDef<PayableCategory>[]>(
    () => [
      {
        id: "name",
        header: t("categories.name"),
        meta: { label: t("categories.name"), className: "whitespace-normal" },
        cell: ({ row }) => names.name(row.original),
      },
      {
        id: "state",
        header: t("categories.state"),
        meta: { label: t("categories.state") },
        cell: ({ row }) => (
          <Badge variant={row.original.active ? "success" : "neutral"}>
            {t(row.original.active ? "categories.inUse" : "categories.stopped")}
          </Badge>
        ),
      },
    ],
    [t, names],
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("categories.title")}
        description={t("categories.description")}
        actions={
          canManage ? (
            <Button
              data-testid="new-category"
              onClick={() => {
                setEditing("new");
              }}
            >
              <Plus aria-hidden="true" />
              {t("categories.add")}
            </Button>
          ) : null
        }
      />
      <PayablesNav />
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={data.data ?? []}
          loading={data.isPending}
          getRowId={(c) => String(c.id)}
          caption={t("categories.title")}
          pageSize={50}
          rowActions={
            canManage
              ? (c) => [
                  {
                    label: t("categories.edit"),
                    icon: <PencilLine />,
                    onSelect: () => {
                      setEditing(c);
                    },
                  },
                ]
              : undefined
          }
          emptyState={<EmptyState bare size="compact" icon={<Tags />} title={t("categories.empty")} />}
          renderCard={(c, ctx) => (
            <div className="card-surface flex items-center justify-between gap-3 p-4" data-testid="category-row">
              <span className="flex min-w-0 flex-col items-start gap-1">
                <span className="font-semibold break-words">{names.name(c)}</span>
                <Badge variant={c.active ? "success" : "neutral"}>
                  {t(c.active ? "categories.inUse" : "categories.stopped")}
                </Badge>
              </span>
              {ctx.actions}
            </div>
          )}
        />
      )}
      {editing === null ? null : (
        <CategoryDialog
          category={editing === "new" ? null : editing}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}
