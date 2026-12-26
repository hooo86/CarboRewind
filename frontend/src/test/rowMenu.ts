import { fireEvent, screen, within } from "@testing-library/react";

/** Open the menu of a table row (or of the only row) and choose an action. */
export function chooseInRow(
  action: string | RegExp,
  row: HTMLElement = document.body,
): void {
  fireEvent.click(within(row).getByRole("button", { name: /^More actions: / }));
  fireEvent.click(screen.getByRole("menuitem", { name: action }));
}
