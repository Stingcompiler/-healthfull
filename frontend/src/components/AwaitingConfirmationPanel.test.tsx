import { fireEvent, render, screen } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import i18n from "@/i18n";
import type { components } from "@/lib/api/schema";
import { AWAITING_IDLE_MS, AWAITING_REFRESH_MS, awaitingInterval } from "@/lib/awaiting";

import { AwaitingConfirmationPanel } from "./AwaitingConfirmationPanel";

type Line = components["schemas"]["AwaitingLineOut"];

function line(id: number): Line {
  return {
    id,
    kind: "drug",
    quantity: 2,
    paid_at: "2026-12-23T08:00:00Z",
    visit_id: id,
    visit_number: `V26-00000${String(id)}`,
    service: { id: 1, code: "D1", name_ar: "أموكسيسيلين", name_en: "Amoxicillin" },
    patient: {
      id,
      file_no: `P26-00000${String(id)}`,
      full_name_ar: "مريض",
      full_name_en: `Patient ${String(id)}`,
      sex: "male",
      phone: "",
      date_of_birth: null,
      is_incomplete: false,
    },
  };
}

describe("AwaitingConfirmationPanel", () => {
  beforeAll(async () => {
    await i18n.changeLanguage("en");
  });
  afterAll(async () => {
    await i18n.changeLanguage("ar");
  });

  it("shows nothing while no line waits, as when the policy is off", () => {
    const { container, rerender } = render(<AwaitingConfirmationPanel lines={undefined} onReleased={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<AwaitingConfirmationPanel lines={[]} onReleased={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says who waits and what to do", () => {
    render(<AwaitingConfirmationPanel lines={[line(1)]} onReleased={vi.fn()} />);
    expect(screen.getByText("Waiting for transfer confirmation: 1")).toBeInTheDocument();
    expect(screen.getByText(/Ask the cashier supervisor or the accountant/)).toBeInTheDocument();
    expect(screen.getByTestId("awaiting-line")).toHaveTextContent(/Patient 1.*P26-000001.*Amoxicillin.*Qty: 2/);
  });

  it("shows the first five and opens the rest", () => {
    render(<AwaitingConfirmationPanel lines={[1, 2, 3, 4, 5, 6].map(line)} onReleased={vi.fn()} />);
    expect(screen.getAllByTestId("awaiting-line")).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Show all (6)" }));
    expect(screen.getAllByTestId("awaiting-line")).toHaveLength(6);
  });

  it("refreshes the work list only when a line is released", () => {
    const onReleased = vi.fn();
    const { rerender } = render(<AwaitingConfirmationPanel lines={[line(1)]} onReleased={onReleased} />);
    rerender(<AwaitingConfirmationPanel lines={[line(1), line(2)]} onReleased={onReleased} />);
    expect(onReleased).not.toHaveBeenCalled();
    rerender(<AwaitingConfirmationPanel lines={[line(2)]} onReleased={onReleased} />);
    expect(onReleased).toHaveBeenCalledTimes(1);
    rerender(<AwaitingConfirmationPanel lines={[]} onReleased={onReleased} />);
    expect(onReleased).toHaveBeenCalledTimes(2);
  });

  it("asks often while someone waits, rarely otherwise", () => {
    expect(awaitingInterval({ state: { data: [line(1)] } })).toBe(AWAITING_REFRESH_MS);
    expect(awaitingInterval({ state: { data: [] } })).toBe(AWAITING_IDLE_MS);
    expect(awaitingInterval({ state: { data: undefined } })).toBe(AWAITING_IDLE_MS);
  });
});
