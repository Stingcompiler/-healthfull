import { HandCoins, ReceiptText } from "lucide-react";

import type { NavItem } from "@/app/nav-types";

export const nav: NavItem[] = [
  {
    id: "doctor-shares",
    to: "/doctor-shares",
    labelKey: "doctorShares",
    icon: HandCoins,
    group: "finance",
    order: 65,
    permission: "doctor_shares.view",
  },
  {
    // A doctor the center lets in. Whoever sees every statement finds their own there.
    id: "my-statements",
    to: "/my-statements",
    labelKey: "myStatements",
    icon: ReceiptText,
    group: "finance",
    order: 66,
    permission: "doctor_shares.view_own",
    unless: "doctor_shares.view",
  },
];
