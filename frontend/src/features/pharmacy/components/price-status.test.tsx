import { render, screen } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import i18n from "@/i18n";

import { marginSearch } from "../lib/margin-search";
import { PRICE_STATUSES } from "../types";
import { PercentText, PriceStatusBadge, UnitAmount } from "./price-status";

describe("price against cost", () => {
  beforeAll(async () => {
    await i18n.changeLanguage("en");
  });
  afterAll(async () => {
    await i18n.changeLanguage("ar");
  });

  it("never shows a margin that cannot be worked out as a number", () => {
    render(<PercentText value={null} />);
    expect(screen.getByLabelText("Cannot be worked out")).toHaveTextContent("—");
  });

  it("shows a loss as a negative margin and a cost to four decimals", () => {
    render(
      <>
        <PercentText value="-12.5" />
        <UnitAmount value="2.5075" missing="No cost" />
        <UnitAmount value={null} missing="No cost" />
      </>,
    );
    expect(screen.getByText("-12.5%")).toHaveClass("text-danger-fg");
    expect(screen.getByText("2.5075")).toBeInTheDocument();
    expect(screen.getByText("No cost")).toBeInTheDocument();
  });

  it("names every status, and the link opens on one", () => {
    for (const status of PRICE_STATUSES) {
      const { unmount } = render(<PriceStatusBadge status={status} />);
      expect(screen.getByText(i18n.t(`pharmacy:margins.status.${status}`))).toHaveAttribute("data-status", status);
      unmount();
    }
    expect(marginSearch({ status: "below_cost" })).toEqual({ status: "below_cost" });
    expect(marginSearch({ status: "bogus" })).toEqual({});
  });
});
