import { Link, useParams } from "@tanstack/react-router";
import { Phone, Users } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { ChevronPrev } from "@/components/icons";
import { PageHeader } from "@/components/PageHeader";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { usePharmacyOptions } from "../api";
import { QtyText } from "../components/common";
import { HeldBadge } from "../components/Held";
import { PharmacyNav } from "../components/PharmacyNav";
import { useHold, useHoldRecipients, useReleaseHold } from "../holds-api";
import { useNames } from "../lib/use-names";
import type { BatchHold, HoldRecipient } from "../types";

/** One hold: what is kept back and why, its release, and who was given the batch (ADR 0037). */
export function HoldPage() {
  const { holdId } = useParams({ from: "/_app/pharmacy/holds/$holdId" });
  const { t } = useTranslation(["pharmacy", "errors"]);
  const translateError = useTranslateError();
  const names = useNames();
  const hold = useHold(Number(holdId));
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={hold.data ? names.item(hold.data.batch) : t("holds.one")}
        description={
          hold.data ? (
            <>
              {t("batch.number")} <bdi className="num">{hold.data.batch.batch_no}</bdi>
            </>
          ) : undefined
        }
        documentTitle={hold.data ? names.item(hold.data.batch) : t("holds.one")}
        eyebrow={
          <Link
            to="/pharmacy/holds"
            className="inline-flex items-center gap-1 text-sm text-primary-strong hover:underline"
          >
            <ChevronPrev className="size-4" />
            {t("holds.back")}
          </Link>
        }
      />
      <PharmacyNav />
      {hold.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(hold.error)}
        </AlertCard>
      ) : hold.isPending ? (
        <Skeleton className="h-64" />
      ) : (
        <HoldBody hold={hold.data} />
      )}
    </div>
  );
}

function HoldBody({ hold }: { hold: BatchHold }) {
  const { t } = useTranslation("pharmacy");
  const canSeePatients = usePermission("patients.view");
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <HoldDetails hold={hold} />
      {canSeePatients ? (
        <Recipients hold={hold} />
      ) : (
        <AlertCard variant="info" title={t("holds.recipients.title")}>
          {t("holds.recipients.noAccess")}
        </AlertCard>
      )}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-0.5">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

function HoldDetails({ hold }: { hold: BatchHold }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const options = usePharmacyOptions();
  const canRelease = usePermission("pharmacy.release_hold");
  const release = useReleaseHold();
  const [releasing, setReleasing] = useState(false);
  const { batch } = hold;
  const done = hold.release;
  return (
    <section
      className="card-surface grid gap-4 p-4 md:p-(--d-card-pad)"
      aria-labelledby="hold-details"
      data-testid="hold-details"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="hold-details" className="text-base font-semibold">
          {t("holds.details")}
        </h2>
        {done ? <Badge variant="neutral">{t("holds.released")}</Badge> : <HeldBadge />}
      </div>
      <dl className="grid gap-3 text-sm">
        <Fact label={t("holds.reason")}>
          <span className="font-medium">{names.label(hold.reason)}</span>
          {hold.note ? <span className="block">{hold.note}</span> : null}
        </Fact>
        <Fact label={t("holds.placed")}>
          {names.person(hold.placed_by)} · <DateText value={hold.placed_at} format="datetime" />
        </Fact>
        <Fact label={t("holds.where")}>{hold.store ? names.name(hold.store) : t("common.allStores")}</Fact>
        <Fact label={t("holds.kept")}>
          <QtyText value={hold.on_hand} unit={names.baseUnit(batch)} className="font-medium" />
        </Fact>
        <Fact label={t("batch.expiry")}>
          <DateText value={batch.expiry_date} />
        </Fact>
        {hold.temperature_point ? (
          <Fact label={t("holds.fromTemperature")}>
            <Link
              to="/pharmacy/temperature/$pointId"
              params={{ pointId: String(hold.temperature_point.id) }}
              className="font-medium text-primary-strong hover:underline"
            >
              {names.name(hold.temperature_point)}
            </Link>
          </Fact>
        ) : null}
        {hold.follows_id !== null ? (
          <Fact label={t("holds.follows")}>
            <Link
              to="/pharmacy/holds/$holdId"
              params={{ holdId: String(hold.follows_id) }}
              className="font-medium text-primary-strong hover:underline"
            >
              {t("holds.firstHold")}
            </Link>
          </Fact>
        ) : null}
      </dl>
      {done ? (
        <div className="grid gap-1 rounded-control border border-border p-3 text-sm" data-testid="hold-release">
          <span className="font-medium">{t("holds.releasedBecause", { reason: names.label(done.reason) })}</span>
          {done.note ? <span className="break-words">{done.note}</span> : null}
          <span className="text-xs text-muted">
            {t("holds.by", { name: names.person(done.released_by) })}{" "}
            <DateText value={done.released_at} format="datetime" />
          </span>
        </div>
      ) : (
        <>
          <p className="text-sm text-muted">{t("holds.stillAllowed")}</p>
          {hold.other_holds > 0 ? (
            <AlertCard variant="warning" title={t("holds.otherHolds", { count: hold.other_holds })} />
          ) : null}
          {!canRelease ? null : hold.other_person_releases ? (
            <AlertCard variant="info" title={t("holds.otherPersonTitle")}>
              {t("holds.otherPerson")}
            </AlertCard>
          ) : (
            <Button
              variant="outline"
              className="justify-self-start"
              onClick={() => {
                setReleasing(true);
              }}
              data-testid="hold-release-open"
            >
              {t("holds.release")}
            </Button>
          )}
        </>
      )}
      <ReasonDialog
        open={releasing}
        onOpenChange={setReleasing}
        title={t("holds.releaseTitle")}
        description={t("holds.releaseDescription")}
        reasons={(options.data?.reasons_batch_release ?? []).map((r) => ({ code: r.code, label: names.label(r) }))}
        confirmLabel={t("holds.release")}
        onSubmit={async ({ code, note }) => {
          await release.mutateAsync({ holdId: hold.id, body: { reason: code, note } });
        }}
      />
    </section>
  );
}

/** Who was given the batch, to be called: staff with the right to see patients only. */
function Recipients({ hold }: { hold: BatchHold }) {
  const { t } = useTranslation(["pharmacy", "errors"]);
  const translateError = useTranslateError();
  const names = useNames();
  const list = useHoldRecipients(hold.id, true);
  const unit = names.baseUnit(hold.batch);
  return (
    <section
      className="card-surface grid gap-3 p-4 md:p-(--d-card-pad)"
      aria-labelledby="hold-recipients"
      data-testid="hold-recipients"
    >
      <div>
        <h2 id="hold-recipients" className="text-base font-semibold">
          {t("holds.recipients.title")}
        </h2>
        <p className="mt-1 text-sm text-muted">
          {list.data?.store
            ? t("holds.recipients.fromStore", { store: names.name(list.data.store) })
            : t("holds.recipients.description")}
        </p>
      </div>
      {list.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(list.error)}
        </AlertCard>
      ) : list.isPending ? (
        <Skeleton className="h-24" />
      ) : list.data.recipients.length === 0 ? (
        <EmptyState bare size="compact" icon={<Users />} title={t("holds.recipients.empty")} />
      ) : (
        <ul className="divide-y divide-border">
          {list.data.recipients.map((r) => (
            <RecipientRow key={r.patient.id} recipient={r} unit={unit} />
          ))}
        </ul>
      )}
    </section>
  );
}

function RecipientRow({ recipient, unit }: { recipient: HoldRecipient; unit: string }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const { patient } = recipient;
  return (
    <li className="grid gap-1.5 py-3 text-sm first:pt-0 last:pb-0" data-testid="hold-recipient">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <span className="flex min-w-0 grow basis-48 flex-col">
          <Link
            to="/patients/$patientId"
            params={{ patientId: String(patient.id) }}
            className="font-semibold break-words text-primary-strong hover:underline"
          >
            {names.person(patient)}
          </Link>
          <bdi className="self-start num text-xs text-muted">{patient.file_no}</bdi>
        </span>
        {recipient.phone ? (
          <a
            href={`tel:${recipient.phone}`}
            className="inline-flex min-h-9 items-center gap-1.5 font-medium text-primary-strong hover:underline"
          >
            <Phone className="size-4 shrink-0" aria-hidden="true" />
            <bdi dir="ltr" className="num">
              {recipient.phone}
            </bdi>
          </a>
        ) : (
          <span className="text-muted">{t("holds.recipients.noPhone")}</span>
        )}
      </div>
      <span className="flex flex-wrap gap-x-3 gap-y-1">
        <span>
          {t("holds.recipients.given")} <QtyText value={recipient.given} unit={unit} className="font-medium" />
        </span>
        {recipient.returned > 0 ? (
          <span>
            {t("holds.recipients.returned")} <QtyText value={recipient.returned} unit={unit} />
          </span>
        ) : null}
      </span>
      <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted">
        {recipient.dispenses.map((d) => (
          <span key={d.number}>
            <bdi className="num">{d.number}</bdi> <DateText value={d.dispensed_at} format="datetime" />
          </span>
        ))}
      </span>
    </li>
  );
}
