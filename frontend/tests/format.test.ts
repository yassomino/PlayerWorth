import { expect, test } from "vitest";
import { formatDifference, formatMoney } from "@/lib/format";
test.each([
  [82459040, "€82.5M"],
  [950000, "€950K"],
  [-2100000, "-€2.1M"],
  [0, "€0"],
  [200000000, "€200M"],
])("formats %s", (value, expected) =>
  expect(formatMoney(value as number)).toBe(expected),
);
test("signed differences", () => {
  expect(formatDifference(29286296)).toBe("+€29.3M");
  expect(formatDifference(-70381864)).toBe("-€70.4M");
});
// formatMoney also renders gaps, which can be negative. Estimates never are:
// the API floors them at zero (output rule nonnegative_floor_v1).
test("negative amounts keep their sign", () => {
  expect(formatMoney(-102108.9375)).toBe("-€102.1K");
});
