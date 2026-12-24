import { Link, useRouterState } from "@tanstack/react-router";
import { ReceiptText, Scale, UserRoundSearch, type LucideIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

interface SharesLink {
  to: "/doctor-shares" | "/doctor-shares/unassigned" | "/doctor-shares/rules";
  key: "statements" | "unassigned" | "rules";
  icon: LucideIcon;
}

const LINKS: readonly SharesLink[] = [
  { to: "/doctor-shares", key: "statements", icon: ReceiptText },
  { to: "/doctor-shares/unassigned", key: "unassigned", icon: UserRoundSearch },
  { to: "/doctor-shares/rules", key: "rules", icon: Scale },
];

/** The module's three screens; every one needs `doctor_shares.view` (the nav entry's permission). */
export function SharesNav() {
  const { t } = useTranslation("doctorshares");
  const pathname = useRouterState({ select: (s) => s.location.pathname }).replace(/\/+$/, "");
  const current = LINKS.find((l) => l.to === pathname)?.to ?? "/doctor-shares";
  return (
    <nav aria-label={t("nav.label")} className="print:hidden">
      <ul className="flex flex-wrap gap-2">
        {LINKS.map((link) => {
          const Icon = link.icon;
          const active = current === link.to;
          return (
            <li key={link.to}>
              <Link
                to={link.to}
                data-testid={`shares-nav-${link.key}`}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "inline-flex h-11 items-center gap-1.5 rounded-control border px-3 text-sm font-medium whitespace-nowrap focus-ring md:h-9",
                  active
                    ? "border-primary bg-primary-soft text-primary-strong"
                    : "border-border bg-surface text-fg-muted hover:bg-accent hover:text-accent-fg",
                )}
              >
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                {t(`nav.${link.key}`)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
