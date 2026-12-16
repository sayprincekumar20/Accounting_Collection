// @vitest-environment jsdom
// The contact funnel on the Overview page tells AR how many clients reached each step, what they owe, their share of
// the approved clients, and who they are (Prince, 16 Dec).
import { afterEach, describe, expect, it } from "vitest";
import { createElement } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { FunnelPanel } from "../src/components/collections/ArInsights";

afterEach(cleanup);

const funnel = [
  { step: "Approved", clients: 2, amount: 4000, pct: 100, names: ["B Co", "A Co"] },
  { step: "Texted", clients: 2, amount: 4000, pct: 100, names: ["B Co", "A Co"] },
  { step: "Replied", clients: 1, amount: 1000, pct: 50, names: ["A Co"] },
  { step: "Called", clients: 0, amount: 0, pct: 0, names: [] },
  { step: "Answered", clients: 0, amount: 0, pct: 0, names: [] },
  { step: "Promised", clients: 1, amount: 1000, pct: 50, names: ["A Co"] },
];

describe("FunnelPanel", () => {
  it("shows each step's clients, amount, share of approved, and what the step means", () => {
    render(createElement(FunnelPanel, { funnel }));
    expect(screen.getAllByText("PHP 4,000.00 approved · 100% of approved clients").length).toBe(2);
    expect(screen.getAllByText("PHP 1,000.00 approved · 50% of approved clients").length).toBe(2);
    expect(screen.getByText(/wrote back by email, SMS, Viber or WhatsApp/)).toBeTruthy();
  });
  it("lists who is at a step when AR opens it", () => {
    render(createElement(FunnelPanel, { funnel }));
    expect(screen.queryByText("A Co")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Replied/ }));
    expect(screen.getByText("A Co")).toBeTruthy();
  });
  it("says when nobody reached a step", () => {
    render(createElement(FunnelPanel, { funnel }));
    fireEvent.click(screen.getByRole("button", { name: /Called/ }));
    expect(screen.getByText("No client at this step yet.")).toBeTruthy();
  });
});
