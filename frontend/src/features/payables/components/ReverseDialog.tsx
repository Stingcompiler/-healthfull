import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { ReasonDialog } from "@/components/ReasonDialog";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";

import { useReverseVoucher } from "../api";
import type { MoneyRoute, VoucherDetail } from "../types";

/** Takes a paid voucher back: why, and where the money returned to. */
export function ReverseDialog({ voucher, onClose }: { voucher: VoucherDetail; onClose: () => void }) {
  const { t } = useTranslation("payables");
  const id = useId();
  const reverse = useReverseVoucher();
  const [route, setRoute] = useState<MoneyRoute>(voucher.return_routes[0] ?? "safe");
  return (
    <ReasonDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("detail.reverseTitle", { number: voucher.number })}
      description={t("detail.reverseHint")}
      reasons={[]}
      destructive
      confirmLabel={t("detail.reverse")}
      onSubmit={async ({ note }) => {
        await reverse.mutateAsync({ voucherId: voucher.id, reason: note, route });
      }}
    >
      <div className="grid gap-2">
        <p id={`${id}-label`} className="text-sm font-medium">
          {t("detail.returnTo")}
        </p>
        <RadioGroup
          value={route}
          aria-labelledby={`${id}-label`}
          onValueChange={(next) => {
            setRoute(next as MoneyRoute);
          }}
        >
          {voucher.return_routes.map((r) => (
            <div key={r} className="flex items-center gap-2">
              <RadioGroupItem value={r} id={`${id}-${r}`} />
              <Label htmlFor={`${id}-${r}`}>{t(`detail.return.${r}`)}</Label>
            </div>
          ))}
        </RadioGroup>
      </div>
    </ReasonDialog>
  );
}
