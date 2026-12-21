// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ContactClientButton } from "../src/components/collections/ContactClientDialog";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = (client: Record<string, string>) =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(ContactClientButton, {
        client: {
          client_id: "A___1",
          client_name: "Alpha Co",
          contact_person: "",
          email: "",
          phone: "",
          ...client,
        },
        amountDue: 192580.9,
        dueDate: "2026-12-25",
      }),
    ),
  );

describe("Contact dialog", () => {
  it("takes focus, is named, closes on Escape and gives focus back", () => {
    show({ phone: "09171234567" });
    const opener = screen.getByRole("button", { name: "Contact" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Contact Alpha Co" });
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(screen.getByText(/PHP 192,580.90/)).toBeTruthy();
    expect(screen.getByText(/due 25 Dec 2026/)).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
  it("keeps Tab inside the dialog", () => {
    show({ phone: "09171234567" });
    fireEvent.click(screen.getByRole("button", { name: "Contact" }));
    const dialog = screen.getByRole("dialog");
    const focusables = dialog.querySelectorAll<HTMLElement>("button:not([disabled]), a[href]");
    focusables[focusables.length - 1]!.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(focusables[0]);
  });
  it("with no usable channel, offers to fix the contact details", () => {
    show({});
    fireEvent.click(screen.getByRole("button", { name: "Contact" }));
    const fix = screen.getByRole("link", { name: "Add contact details" });
    expect(fix.getAttribute("href")).toBe("/contacts?q=Alpha%20Co");
  });
});
