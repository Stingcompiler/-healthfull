import { useNavigate, useSearch } from "@tanstack/react-router";
import { ArrowLeftRight, Upload } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTranslateError } from "@/lib/api/translate-error";
import { formatNumber } from "@/lib/format";

import { useBanks, useStatementOverview } from "../api";
import { CashierNav } from "../components/CashierNav";
import { ClaimList, Period, ReadyList, ReviewList, StatementFiles, UnclaimedList } from "../components/StatementLists";
import { StatementUpload } from "../components/StatementUpload";
import type { StatementView } from "../lib/statement";
import { useNames } from "../lib/use-names";
import type { BankStatement } from "../types";

const LISTS = ["ready", "review", "missing", "uncovered", "unclaimed"] as const;

/**
 * Bank statements against claimed transfers (FEATURES 6.10, ADR 0034). The statement only
 * proposes: a person who may confirm transfers ticks or picks a match, and the ordinary
 * confirmation runs. A claim the bank does not list is shown with the days that are covered
 * and is never rejected here.
 */
export function BankStatementPage() {
  const { t } = useTranslation(["cashier", "errors"]);
  const translateError = useTranslateError();
  const names = useNames();
  const navigate = useNavigate();
  const search = useSearch({ strict: false });
  const banks = useBanks();
  const options = banks.data ?? [];
  const wanted = "bank" in search && typeof search.bank === "string" ? search.bank : "";
  const bank = options.find((b) => b.code === wanted)?.code ?? options[0]?.code ?? "";
  const view = ("view" in search ? search.view : undefined) ?? "ready";
  const overview = useStatementOverview(bank);
  const [loaded, setLoaded] = useState<BankStatement | null>(null);

  const go = (next: { bank?: string; view?: StatementView }) => {
    void navigate({ to: "/cashier/bank-statement", search: { bank, view, ...next } });
  };

  const data = overview.data;
  const listed = LISTS.find((v) => v === view);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("statement.title")}
        description={t("statement.description")}
        actions={
          <Button
            variant={view === "load" ? "outline" : "default"}
            disabled={!bank}
            onClick={() => {
              setLoaded(null);
              go({ view: view === "load" ? "ready" : "load" });
            }}
            data-testid="statement-upload"
          >
            {view === "load" ? <ArrowLeftRight aria-hidden="true" /> : <Upload aria-hidden="true" />}
            {t(view === "load" ? "statement.backToLists" : "statement.loadNew")}
          </Button>
        }
      />
      <CashierNav />
      {banks.isError ? (
        <AlertCard variant="danger" live title={t("errors:title")}>
          {translateError(banks.error)}
        </AlertCard>
      ) : null}
      {banks.data && options.length === 0 ? <AlertCard variant="info" title={t("statement.noBanks")} /> : null}
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div className="grid w-full gap-1.5 md:max-w-xs">
          <Label htmlFor="statement-bank">{t("statement.bank")}</Label>
          <Select
            value={bank}
            onValueChange={(code) => {
              setLoaded(null);
              go({ bank: code });
            }}
          >
            <SelectTrigger id="statement-bank" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {options.map((b) => (
                <SelectItem key={b.code} value={b.code}>
                  {names.name(b)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {data ? (
          <p className="text-sm text-muted" data-testid="statement-covered">
            {data.covered.length === 0 ? (
              t("statement.coversNothing")
            ) : (
              <>
                {t("statement.covers")}{" "}
                {data.covered.slice(-3).map((p, i) => (
                  <span key={p.period_from}>
                    {i > 0 ? t("statement.and") : null} <Period from={p.period_from} to={p.period_to} />
                  </span>
                ))}
              </>
            )}
          </p>
        ) : null}
      </div>
      {overview.isError ? (
        <AlertCard variant="danger" live title={t("errors:title")}>
          {translateError(overview.error)}
        </AlertCard>
      ) : null}
      {loaded ? (
        <AlertCard
          variant="success"
          live
          title={t("statement.loadedTitle", { count: loaded.new_rows })}
          onDismiss={() => {
            setLoaded(null);
          }}
        >
          {t("statement.loadedText", { repeated: loaded.incoming_rows - loaded.new_rows })}
        </AlertCard>
      ) : null}

      {bank && view === "load" ? (
        <StatementUpload
          key={bank}
          bank={bank}
          onLoaded={(s) => {
            setLoaded(s);
            go({ view: "ready" });
          }}
        />
      ) : null}
      {bank && view !== "load" ? (
        <Tabs
          value={view}
          onValueChange={(v) => {
            go({ view: v as StatementView });
          }}
        >
          <TabsList aria-label={t("statement.lists")}>
            {LISTS.map((v) => (
              <TabsTrigger key={v} value={v} data-testid={`statement-tab-${v}`}>
                {t(`statement.${v}.tab`)}
                {data ? (
                  <span className="tabular text-muted">{formatNumber(data.counts[v], names.language)}</span>
                ) : null}
              </TabsTrigger>
            ))}
            <TabsTrigger value="statements" data-testid="statement-tab-statements">
              {t("statement.files.tab")}
            </TabsTrigger>
          </TabsList>
          {listed ? <p className="text-sm text-muted">{t(`statement.${listed}.text`)}</p> : null}
          {view === "missing" && data && data.unread_rows > 0 ? (
            <AlertCard variant="warning" title={t("statement.missing.unreadTitle", { count: data.unread_rows })}>
              {t("statement.missing.unreadText")}
            </AlertCard>
          ) : null}
          {view === "ready" ? <ReadyList key={bank} bank={bank} /> : null}
          {view === "review" ? <ReviewList key={bank} bank={bank} /> : null}
          {view === "missing" || view === "uncovered" ? (
            <ClaimList key={`${bank}-${view}`} bank={bank} which={view} />
          ) : null}
          {view === "unclaimed" ? <UnclaimedList key={bank} bank={bank} /> : null}
          {view === "statements" ? <StatementFiles key={bank} bank={bank} /> : null}
        </Tabs>
      ) : null}
    </div>
  );
}
