import { useTranslation } from "react-i18next";

import { useLanguage } from "@/lib/i18n-hooks";
import { pickName } from "@/lib/names";

import type { Report } from "../types";

/** What a report's figures include and leave out, in the server's words. */
export function ReportNotes({ notes }: { notes: Report["notes"] }) {
  const { t } = useTranslation("reports");
  const language = useLanguage();
  if (notes.length === 0) return null;
  return (
    <section
      aria-labelledby="report-notes"
      className="flex flex-col gap-2 rounded-card border border-info-border bg-info-bg p-4 text-sm text-info-fg print:border-border print:bg-transparent print:p-0 print:text-fg"
      data-testid="report-notes"
    >
      <h2 id="report-notes" className="font-semibold">
        {t("viewer.notesTitle")}
      </h2>
      <ul className="grid list-disc gap-1 ps-5">
        {notes.map((note) => (
          <li key={note.en}>{pickName(note, language)}</li>
        ))}
      </ul>
    </section>
  );
}
