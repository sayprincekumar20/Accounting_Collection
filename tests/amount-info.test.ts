// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { AMOUNTS } from "../src/lib/amount-definitions";
import { StatCard } from "../src/components/collections/Bits";
import { peso } from "../src/lib/collections";
import { money } from "../src/lib/client-list";

describe("amount definitions", () => {
  it("every kind of amount says what it is, how it is worked out and where it comes from", () => {
    for (const a of Object.values(AMOUNTS)) {
      expect(a.name).toBeTruthy();
      expect(a.meaning).toBeTruthy();
      expect(a.how).toBeTruthy();
      expect(a.source).toBeTruthy();
    }
  });
  it("ties the totals together in one sentence", () => {
    expect(AMOUNTS.outstanding.how).toMatch(/Overdue \+ Not yet due/);
    expect(AMOUNTS.approved.meaning).toMatch(/approved for this week/i);
  });
});

describe("StatCard with an explanation", () => {
  it("has a button that shows how the amount is calculated", () => {
    render(createElement(StatCard, { label: "Overdue", value: "₱1.00", info: "overdue" }));
    const btn = screen.getByRole("button", { name: /how is overdue calculated/i });
    fireEvent.click(btn);
    expect(screen.getByRole("tooltip").textContent).toContain(AMOUNTS.overdue.how);
    expect(screen.getByRole("tooltip").textContent).toContain(AMOUNTS.overdue.source);
  });
});

describe("one money format", () => {
  it("is the same on every page and every computer", () => {
    expect(peso(1234.5)).toBe("PHP 1,234.50");
    expect(money(1234.5)).toBe("PHP 1,234.50");
  });
});
