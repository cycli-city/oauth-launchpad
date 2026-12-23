import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { RichText } from "@/components/rich-text";

afterEach(cleanup);

it("renders code, bold, bullets and paragraphs", () => {
  const { container } = render(
    <RichText text={"Open **Settings** and enter:\n- Name: `Acme`\n- Icon\n\nThen save."} />,
  );
  expect(container.querySelector("strong")?.textContent).toBe("Settings");
  expect(container.querySelector("code")?.textContent).toBe("Acme");
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(container.querySelectorAll("p")).toHaveLength(2);
});

it("shows markup from a web page as text and never runs it", () => {
  const hostile = '<img src=x onerror="alert(1)"> [click](javascript:alert(1))';
  const { container } = render(<RichText text={hostile} />);
  expect(container.querySelector("img, a, script")).toBeNull();
  expect(container.textContent).toContain("<img src=x");
});
