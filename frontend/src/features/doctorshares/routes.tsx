import { createRoute, type AnyRoute } from "@tanstack/react-router";

import { parseMonthSearch } from "./lib/months";
import { MonthPage } from "./pages/MonthPage";
import { MyStatementsPage } from "./pages/MyStatementsPage";
import { RulesPage } from "./pages/RulesPage";
import { StatementPage } from "./pages/StatementPage";
import { StatementPrintPage } from "./pages/StatementPrintPage";
import { UnassignedPage } from "./pages/UnassignedPage";

/** Doctor fee share routes, mounted under the authenticated app layout. */
export function routes<TParent extends AnyRoute>(parent: TParent) {
  const month = createRoute({
    getParentRoute: () => parent,
    path: "/doctor-shares",
    component: MonthPage,
    validateSearch: parseMonthSearch,
  });
  const rules = createRoute({ getParentRoute: () => parent, path: "/doctor-shares/rules", component: RulesPage });
  const unassigned = createRoute({
    getParentRoute: () => parent,
    path: "/doctor-shares/unassigned",
    component: UnassignedPage,
    validateSearch: parseMonthSearch,
  });
  const statement = createRoute({
    getParentRoute: () => parent,
    path: "/doctor-shares/$statementId",
    component: () => <StatementPage scope="all" />,
  });
  const print = createRoute({
    getParentRoute: () => parent,
    path: "/doctor-shares/$statementId/print",
    component: () => <StatementPrintPage scope="all" />,
  });
  const mine = createRoute({ getParentRoute: () => parent, path: "/my-statements", component: MyStatementsPage });
  const myStatement = createRoute({
    getParentRoute: () => parent,
    path: "/my-statements/$statementId",
    component: () => <StatementPage scope="mine" />,
  });
  const myPrint = createRoute({
    getParentRoute: () => parent,
    path: "/my-statements/$statementId/print",
    component: () => <StatementPrintPage scope="mine" />,
  });
  return [month, rules, unassigned, statement, print, mine, myStatement, myPrint] as const;
}
