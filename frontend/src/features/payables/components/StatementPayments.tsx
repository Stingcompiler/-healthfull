import { Link } from "@tanstack/react-router";
import { Banknote } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Can } from "@/components/Can";
import { Button } from "@/components/ui/button";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { usePermission } from "@/lib/auth/hooks";

import { useDoctorPayables } from "../api";
import { VoucherDialog } from "./VoucherDialog";

/** On an approved doctor statement: what was paid of it, and the way to pay the rest. */
export function StatementPayments({ statementId }: { statementId: number }) {
  const { t } = useTranslation("payables");
  const canView = usePermission("payables.view");
  const [paying, setPaying] = useState(false);
  const data = useDoctorPayables({ page: 1, statementId }, canView);
  const s = data.data?.items[0];
  if (!canView || !s) return null;
  return (
    <section className="flex min-w-0 flex-col gap-2" data-testid="statement-payments">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">{t("statement.title")}</h2>
        <span className="flex flex-wrap gap-2">
          <Button asChild size="sm" variant="outline">
            <Link to="/payables/doctors">{t("doctors.title")}</Link>
          </Button>
          {s.remaining === "0.00" ? null : (
            <Can permission="payables.record">
              <Button
                size="sm"
                data-testid="pay-statement"
                onClick={() => {
                  setPaying(true);
                }}
              >
                <Banknote aria-hidden="true" />
                {t("doctors.pay")}
              </Button>
            </Can>
          )}
        </span>
      </div>
      <AmountTiles
        tiles={[
          { key: "paid", label: t("doctors.paid"), value: s.paid },
          { key: "waiting", label: t("doctors.waiting"), value: s.waiting },
          { key: "remaining", label: t("doctors.remaining"), value: s.remaining, strong: true },
        ]}
      />
      <VoucherDialog
        subject={paying ? { kind: "doctor", statement: s } : null}
        onClose={() => {
          setPaying(false);
        }}
        onCreated={() => undefined}
      />
    </section>
  );
}
