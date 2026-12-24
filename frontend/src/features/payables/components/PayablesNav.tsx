import { Link, useRouterState } from "@tanstack/react-router";
import { ReceiptText, Stethoscope, Tags, Truck, type LucideIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

interface PayablesLink {
  to: "/payables" | "/payables/vouchers" | "/payables/doctors" | "/payables/categories";
  key: "suppliers" | "vouchers" | "doctors" | "categories";
  icon: LucideIcon;
}

const LINKS: readonly PayablesLink[] = [
  { to: "/payables", key: "suppliers", icon: Truck },
  { to: "/payables/vouchers", key: "vouchers", icon: ReceiptText },
  { to: "/payables/doctors", key: "doctors", icon: Stethoscope },
  { to: "/payables/categories", key: "categories", icon: Tags },
];

/** The module's lists; every one needs `payables.view` (the nav entry's permission). */
export function PayablesNav() {
  const { t } = useTranslation("payables");
  const pathname = useRouterState({ select: (s) => s.location.pathname }).replace(/\/+$/, "");
  return (
    <nav aria-label={t("nav.label")} className="print:hidden">
      <ul className="flex flex-wrap gap-2">
        {LINKS.map((link) => {
          const Icon = link.icon;
          const active = pathname === link.to;
          return (
            <li key={link.to}>
              <Link
                to={link.to}
                data-testid={`payables-nav-${link.key}`}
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
