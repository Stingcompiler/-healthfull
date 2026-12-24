import { Undo2 } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { MoneyText } from "@/components/MoneyText";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { useReceiptSupplier, useRequestReceiptReturn } from "../api";
import { normalizeDigits, parseWhole } from "../lib/qty";
import { useNames } from "../lib/use-names";
import type { GoodsReceipt, ReceiptSupplier } from "../types";
import { DocStatusBadge, ErrorAlert, LabeledField } from "./common";

/** While posting: once supplier accounts run, the receipt becomes a debt, or is paid in cash. */
export function PayOnDelivery({
  receiptId,
  checked,
  onChange,
}: {
  receiptId: number;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  const { t } = useTranslation("pharmacy");
  const id = useId();
  const supplier = useReceiptSupplier(receiptId);
  if (!supplier.data?.accounts_started) return null;
  return (
    <div className="grid gap-2 rounded-control border border-border p-3">
      <p className="text-sm text-muted">{t("receipts.owedNote")}</p>
      <div className="flex items-start gap-3">
        <Switch id={id} checked={checked} onCheckedChange={onChange} data-testid="pay-on-delivery" />
        <div className="grid min-w-0 gap-0.5">
          <Label htmlFor={id}>{t("receipts.payOnDelivery")}</Label>
          <p className="text-xs text-pretty text-muted">{t("receipts.payOnDeliveryHint")}</p>
        </div>
      </div>
    </div>
  );
}

/** A posted receipt: what is still owed on it, and what of it went back to the supplier. */
export function ReceiptSupplierSection({ receipt }: { receipt: GoodsReceipt }) {
  const { t } = useTranslation("pharmacy");
  const canReturn = usePermission("pharmacy.request_adjustment");
  const supplier = useReceiptSupplier(receipt.id);
  const [returning, setReturning] = useState(false);
  if (supplier.isPending) return <Skeleton className="h-20 w-full" />;
  if (supplier.isError) return null;
  const s = supplier.data;
  return (
    <section
      className="grid gap-2 rounded-control border border-border p-3 text-sm"
      data-testid="receipt-supplier-account"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">{t("receipts.supplierAccount")}</h3>
        {canReturn ? (
          <Button
            size="sm"
            variant="outline"
            data-testid="receipt-return"
            onClick={() => {
              setReturning(true);
            }}
          >
            <Undo2 aria-hidden="true" className="rtl:-scale-x-100" />
            {t("receipts.return")}
          </Button>
        ) : null}
      </div>
      {s.open !== null ? (
        <p className="flex items-baseline justify-between gap-2" data-testid="receipt-owed">
          <span className="text-muted">{t("receipts.owed")}</span>
          <MoneyText value={s.open} className="font-semibold" />
        </p>
      ) : s.accounts_started ? (
        <p className="text-muted">{t("receipts.noDebt")}</p>
      ) : null}
      {s.returns.length > 0 ? (
        <div className="grid gap-1">
          <h4 className="font-medium">{t("receipts.returns")}</h4>
          <ul className="grid gap-1">
            {s.returns.map((r) => (
              <li key={r.adjustment_id} className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex flex-wrap items-center gap-2">
                  <bdi className="num">{r.number}</bdi>
                  <DocStatusBadge status={r.status} kind="adjustment" />
                </span>
                <span className="num">{t("receipts.returnUnits", { units: r.units })}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {returning ? (
        <ReturnDialog
          receipt={receipt}
          batches={s.batches}
          onClose={() => {
            setReturning(false);
          }}
        />
      ) : null}
    </section>
  );
}

function ReturnDialog({
  receipt,
  batches,
  onClose,
}: {
  receipt: GoodsReceipt;
  batches: ReceiptSupplier["batches"];
  onClose: () => void;
}) {
  const { t } = useTranslation(["pharmacy", "common"]);
  const translateError = useTranslateError();
  const names = useNames();
  const request = useRequestReceiptReturn();
  const [units, setUnits] = useState<Readonly<Record<number, string>>>({});
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const open = batches.filter((b) => b.returnable > 0);

  const submit = async () => {
    setError(null);
    const typed = open.flatMap((b) => {
      const raw = normalizeDigits(units[b.batch_id] ?? "");
      return raw === "" ? [] : [{ batch: b, quantity: parseWhole(raw) }];
    });
    if (typed.length === 0 || typed.some((x) => x.quantity === null || x.quantity > x.batch.returnable)) {
      setError(t("receipts.returnNothing"));
      return;
    }
    try {
      await request.mutateAsync({
        receiptId: receipt.id,
        lines: typed.map((x) => ({ batch_id: x.batch.batch_id, units: x.quantity ?? 0 })),
        note: note.trim(),
      });
      onClose();
    } catch (e) {
      setError(translateError(e));
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !request.isPending) onClose();
      }}
    >
      <DialogContent className="max-h-[92dvh] overflow-y-auto" data-testid="return-dialog">
        <DialogHeader>
          <DialogTitle>{t("receipts.returnTitle", { number: receipt.number })}</DialogTitle>
          <DialogDescription>{t("receipts.returnHint")}</DialogDescription>
        </DialogHeader>
        {open.length === 0 ? (
          <p className="text-sm text-muted">{t("receipts.nothingReturnable")}</p>
        ) : (
          <>
            <ul className="grid gap-3">
              {open.map((b) => (
                <li key={b.batch_id} className="grid gap-2 rounded-control border border-border p-3 text-sm">
                  <span className="flex min-w-0 flex-col">
                    <span className="font-medium break-words">{names.item(b)}</span>
                    <span className="text-muted">
                      {t("batch.number")} <bdi className="num break-all">{b.batch_no}</bdi> · {t("receipts.returnable")}{" "}
                      <span className="num">{b.returnable}</span> {names.baseUnit(b)}
                    </span>
                  </span>
                  <LabeledField label={t("receipts.returnQty")}>
                    {(id) => (
                      <Input
                        id={id}
                        value={units[b.batch_id] ?? ""}
                        inputMode="numeric"
                        dir="ltr"
                        data-testid="return-units"
                        onChange={(e) => {
                          setUnits((prev) => ({ ...prev, [b.batch_id]: e.target.value }));
                        }}
                      />
                    )}
                  </LabeledField>
                </li>
              ))}
            </ul>
            <LabeledField label={t("receipts.returnNote")}>
              {(id) => (
                <Input
                  id={id}
                  value={note}
                  maxLength={1000}
                  data-testid="return-note"
                  onChange={(e) => {
                    setNote(e.target.value);
                  }}
                />
              )}
            </LabeledField>
          </>
        )}
        <ErrorAlert message={error} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t("common:actions.cancel")}
          </Button>
          {open.length > 0 ? (
            <Button loading={request.isPending} onClick={() => void submit()} data-testid="return-submit">
              {t("receipts.returnSubmit")}
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
