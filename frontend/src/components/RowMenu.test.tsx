import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import i18n from "../i18n";
import { RowMenu, type RowAction } from "./RowMenu";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

const action = (label: string, more: Partial<RowAction> = {}): RowAction => ({
  icon: "edit",
  label,
  title: `${label} Nightly`,
  onClick: vi.fn(),
  ...more,
});
const button = () =>
  screen.getByRole("button", { name: "More actions: Nightly" });
const items = () =>
  screen.queryAllByRole("menuitem").map((i) => i.textContent);

it("lists the actions, the dangerous one last, and runs the chosen one", () => {
  const remove = action("Delete", { danger: true });
  const history = action("History");
  render(<RowMenu name="Nightly" actions={[remove, history]} />);
  expect(items()).toEqual([]);
  fireEvent.click(button());
  expect(button()).toHaveAttribute("aria-expanded", "true");
  expect(items()).toEqual(["History", "Delete"]);
  fireEvent.click(screen.getByRole("menuitem", { name: "History Nightly" }));
  expect(history.onClick).toHaveBeenCalledOnce();
  expect(remove.onClick).not.toHaveBeenCalled();
  expect(items()).toEqual([]);
});

it("is used with the keyboard", () => {
  render(
    <RowMenu
      name="Nightly"
      actions={[action("One", { disabled: true }), action("Two"), action("Three")]}
    />,
  );
  fireEvent.click(button());
  const press = (key: string) =>
    fireEvent.keyDown(document.activeElement as HTMLElement, { key });
  expect(document.activeElement).toHaveTextContent("Two"); // the first usable one
  press("ArrowDown");
  expect(document.activeElement).toHaveTextContent("Three");
  press("ArrowDown");
  expect(document.activeElement).toHaveTextContent("Two");
  press("End");
  expect(document.activeElement).toHaveTextContent("Three");
  press("x");
  press("Escape");
  expect(items()).toEqual([]);
  expect(button()).toHaveFocus();
  fireEvent.click(button());
  press("Tab");
  expect(items()).toEqual([]);
});

it("closes when the page moves or another place is clicked", () => {
  render(<RowMenu name="Nightly" actions={[action("One")]} />);
  for (const leave of [
    () => fireEvent.mouseDown(document.body),
    () => fireEvent.scroll(window),
    () => fireEvent(window, new Event("resize")),
    () => fireEvent.click(button()),
  ]) {
    fireEvent.click(button());
    expect(items()).toEqual(["One"]);
    leave();
    expect(items()).toEqual([]);
  }
});

it("opens above the button at the bottom of the screen", () => {
  render(<RowMenu name="Nightly" actions={[action("One")]} />);
  vi.spyOn(button(), "getBoundingClientRect").mockReturnValue({
    top: window.innerHeight - 30,
    bottom: window.innerHeight - 4,
    right: 500,
  } as DOMRect);
  fireEvent.click(button());
  const top = parseFloat(screen.getByRole("menu").style.top);
  expect(top).toBeLessThan(window.innerHeight - 60);
});

it("shows nothing without actions", () => {
  const { container } = render(<RowMenu name="Nightly" actions={[]} />);
  expect(container).toBeEmptyDOMElement();
});
