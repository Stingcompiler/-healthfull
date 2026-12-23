import { useTranslation } from "react-i18next";

import type { StatementUnreadRow } from "../types";

const SHOWN = 8;

/** Rows of a statement file that could not be read, by their number in the file and why. */
export function UnreadRows({ rows }: { rows: readonly StatementUnreadRow[] }) {
  const { t } = useTranslation("cashier");
  return (
    <ul className="mt-1 list-disc ps-5" data-testid="unread-rows">
      {rows.slice(0, SHOWN).map((r) => (
        <li key={r.row_no}>
          {t("statement.unreadRow", { row: r.row_no, reason: t(`statement.unreadReasons.${r.code}`) })}
        </li>
      ))}
      {rows.length > SHOWN ? <li>{t("statement.unreadMore", { count: rows.length - SHOWN })}</li> : null}
    </ul>
  );
}
