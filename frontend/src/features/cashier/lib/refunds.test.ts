import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { EMPTY_RECIPIENT, needsExplanation, parseRefundSearch, recipientSchema } from "./refunds";

describe("parseRefundSearch", () => {
  it("keeps a known list only", () => {
    expect(parseRefundSearch({ status: "sending", x: 1 })).toEqual({ status: "sending" });
    expect(parseRefundSearch({ status: "gone" })).toEqual({});
  });
});

describe("the recipient of a refund", () => {
  it("needs a name, a bank and an account, and an explanation only when the server asks", () => {
    expect(recipientSchema.safeParse(EMPTY_RECIPIENT).success).toBe(false);
    const filled = { ...EMPTY_RECIPIENT, name: "Osman Ali", bank_name: "Bankak", account: "0912345678" };
    expect(recipientSchema.safeParse(filled).success).toBe(true);
    const refusal = (code: string) => new ApiError(409, { code, message: "", details: {} });
    expect(needsExplanation(refusal("REFUND_RECIPIENT_DIFFERS"))).toBe(true);
    expect(needsExplanation(refusal("REFUND_EXCEEDS_CREDIT"))).toBe(false);
  });
});
