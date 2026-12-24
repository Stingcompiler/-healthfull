import { Coins } from "lucide-react";

import type { NavItem } from "@/app/nav-types";

export const nav: NavItem[] = [
  {
    id: "payables",
    to: "/payables",
    labelKey: "payables",
    icon: Coins,
    group: "finance",
    order: 62,
    permission: "payables.view",
  },
];
