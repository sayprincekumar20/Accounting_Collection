// Contacts to fix also lists what the reminder engine found in Zoho (Prince, 22 Dec 2026): a client the engine cannot
// reach (no Accounting / Primary contact, a parent loop...) appears even when its phone and email look fine.
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/tables", () => ({
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
}));
const { Route } = await import("../src/routes/api/contacts-to-fix");
const get = (
  Route as unknown as { options: { server: { handlers: { GET: () => Promise<Response> } } } }
).options.server.handlers.GET;

const client = (name: string, o: Record<string, unknown> = {}) => ({
  client_id: `${name.toUpperCase()}___x`,
  client_name: name,
  status: "ACTIVE",
  contact_person: "Josephine",
  email: "ap@client.ph",
  phone: "639171234567",
  collection_amount: 1000,
  invoice_numbers: "",
  ...o,
});
let engine: unknown[];
let engineDown: boolean;

beforeEach(() => {
  tables["rJpqXxmxhqJnlLrJ"] = [
    client("Good Eats", { invoice_numbers: "32142" }),
    client("Joels Place", { invoice_numbers: "MS 20072, MS 20092" }),
    client("No Mobile Co", { phone: "", invoice_numbers: "9001" }),
    client("Fine Co", { invoice_numbers: "1" }),
  ];
  engineDown = false;
  engine = [
    { code: "NO_CONTACT", label: "No Accounting or Primary contact", how_to_fix: "Tag a contact as Accounting.", chain: "", payer_name: "GOOD EATS", detail: "32142" },
    { code: "LOOP", label: "Parent loop", how_to_fix: "Remove one parent.", chain: "RETAIL > FOOD SERVICE", payer_name: "JOELS", detail: "MS 20092" },
    { code: "NO_MOBILE", label: "No mobile", how_to_fix: "Add a mobile.", chain: "", payer_name: "NO MOBILE CO", detail: "9001" },
  ]; // prettier-ignore
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      engineDown ? new Response("{}", { status: 500 }) : Response.json({ items: engine }),
    ),
  );
});
afterEach(() => vi.unstubAllGlobals());

const items = async () =>
  ((await (await get()).json()) as { items: { client_name: string; issues: { code: string; label: string; detail: string }[] }[] }).items; // prettier-ignore

describe("Contacts to fix with the engine's findings", () => {
  it("lists a client the engine cannot reach, with the engine's reason and how to fix it", async () => {
    const list = await items();
    const good = list.find((x) => x.client_name === "Good Eats")!;
    expect(good.issues).toEqual([
      {
        code: "ZOHO_SETUP",
        label: "No Accounting or Primary contact",
        detail: "Tag a contact as Accounting.",
      },
    ]);
    const joel = list.find((x) => x.client_name === "Joels Place")!;
    expect(joel.issues[0]).toEqual({
      code: "ZOHO_SETUP",
      label: "Parent loop",
      detail: "RETAIL > FOOD SERVICE. Remove one parent.",
    });
    expect(list.some((x) => x.client_name === "Fine Co")).toBe(false);
  });

  it("does not repeat a problem the page already shows in its own words", async () => {
    const noMobile = (await items()).find((x) => x.client_name === "No Mobile Co")!;
    expect(noMobile.issues.map((i) => i.code)).toEqual(["NO_MOBILE"]);
  });

  it("still lists the page's own checks when the engine cannot be asked", async () => {
    engineDown = true;
    const list = await items();
    expect(list.map((x) => x.client_name)).toEqual(["No Mobile Co"]);
  });
});
