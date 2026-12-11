// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { createElement } from "react";
import { cleanup, render } from "@testing-library/react";
import { AssistantHome } from "../src/components/assistant/AssistantHome";

afterEach(cleanup);

describe("Assistant home", () => {
  it("still opens when the home data comes back incomplete", () => {
    const partial = {} as Parameters<typeof AssistantHome>[0]["data"];
    expect(() =>
      render(
        createElement(AssistantHome, {
          data: partial,
          loading: false,
          failed: false,
          onAsk: () => {},
          onNavigate: () => {},
        }),
      ),
    ).not.toThrow();
  });
});
