import "@/features/cashier/components/print.css";

import { Printer } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { useCenterName } from "@/lib/center/hooks";

const PAGE_RULE = "@page { size: A4; margin: 15mm; }";

/** An A4 document on white paper under the center's name, with its way back and a print button. */
export function PaperPage({
  title,
  back,
  loading,
  error,
  signatures,
  children,
  testId,
}: {
  title: string;
  back: ReactNode;
  loading: boolean;
  error: unknown;
  signatures: readonly string[];
  children: ReactNode;
  testId: string;
}) {
  const { t } = useTranslation(["payables", "common", "errors"]);
  const translateError = useTranslateError();
  const center = useCenterName();
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <style>{PAGE_RULE}</style>
      <PageHeader
        title={title}
        className="print:hidden"
        actions={
          <>
            <Button asChild variant="outline">
              {back}
            </Button>
            <Button
              onClick={() => {
                window.print();
              }}
            >
              <Printer aria-hidden="true" />
              {t("common:actions.print")}
            </Button>
          </>
        }
      />
      {loading ? (
        <Skeleton className="mx-auto h-96 w-full max-w-[210mm]" />
      ) : error ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(error)}
        </AlertCard>
      ) : (
        <div className="flex min-w-0 justify-center">
          <article
            data-print-root
            data-print-format="a4"
            data-theme="light"
            data-testid={testId}
            className="flex w-full max-w-[210mm] min-w-0 flex-col gap-4 bg-surface p-4 text-sm text-fg shadow-card md:p-10"
          >
            <header className="border-b border-border pb-3">
              <p className="text-lg font-semibold">{center}</p>
              <p className="mt-1 text-base font-semibold">{title}</p>
            </header>
            {children}
            <div className="mt-6 grid gap-6 sm:grid-cols-3">
              {signatures.map((label) => (
                <p key={label} className="border-t border-border pt-1 text-xs text-muted">
                  {label}
                </p>
              ))}
            </div>
          </article>
        </div>
      )}
    </div>
  );
}
