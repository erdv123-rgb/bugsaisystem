// An in-app "OK / Cancel" question in place of the browser's window.confirm: a modal <dialog> in
// the middle of the screen over a dimmed page (styles: .confirm-dialog in src/styles/components.css).
// Resolves true on OK, false on Cancel, Escape or a click outside the box. Built with plain DOM
// (text only, never HTML), so any component can await it without extra React state.

export type ConfirmOptions = {
  title?: string;
  okLabel?: string;
  cancelLabel?: string;
  /** A destructive action (delete, undo): the OK button is red. */
  danger?: boolean;
};

export function confirmDialog(message: string, options: ConfirmOptions = {}): Promise<boolean> {
  if (typeof document === "undefined") return Promise.resolve(false);
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = options.danger ? "confirm-dialog confirm-dialog--danger" : "confirm-dialog";
    dialog.setAttribute("aria-labelledby", "confirm-dialog-title");

    const title = document.createElement("h2");
    title.id = "confirm-dialog-title";
    title.textContent = options.title ?? "Please confirm";
    const text = document.createElement("p");
    text.textContent = message;

    const form = document.createElement("form");
    form.method = "dialog";
    form.className = "confirm-dialog-actions";
    const button = (label: string, value: string) => {
      const element = document.createElement("button");
      element.type = "submit";
      element.value = value;
      element.textContent = label;
      element.dataset.role = value;
      return element;
    };
    const cancel = button(options.cancelLabel ?? "Cancel", "cancel");
    const ok = button(options.okLabel ?? "OK", "ok");
    form.append(cancel, ok);
    dialog.append(title, text, form);

    // A click on the dimmed area (the dialog element itself, outside its box) cancels.
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      const inside = event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
      if (!inside) dialog.close("cancel");
    });
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok");
      dialog.remove();
    }, { once: true });

    document.body.append(dialog);
    dialog.showModal();
    ok.focus();
  });
}
