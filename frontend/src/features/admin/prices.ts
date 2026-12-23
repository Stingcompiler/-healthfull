/** A price as typed: digits (Latin, Arabic-Indic or Persian) with at most two decimals. */
export const PRICE = /^[0-9٠-٩۰-۹]+([.٫][0-9٠-٩۰-۹]{1,2})?$/;

/** What prices may be rounded to (SDG): from exact cents to the thousand. */
export const PRICE_STEPS = ["0.01", "1", "5", "10", "50", "100", "500", "1000"] as const;
