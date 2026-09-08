/**
 * @vitest-environment happy-dom
 */
import { beforeEach, describe, expect, it } from "vitest";

import { DeckNameModal, DeckSelectModal } from "./deck-modals";

describe("DeckNameModal", () => {
  beforeEach(() => {
    document.body.replaceChildren();
  });

  it("submits trimmed name on Create click", async () => {
    const result = new Promise<string | null>((resolve) => {
      const modal = new DeckNameModal({} as never, resolve);
      modal.open();
      const input = modal.contentEl.querySelector("input");
      expect(input).not.toBeNull();
      input!.value = "  Матан  ";
      const createBtn = Array.from(modal.contentEl.querySelectorAll("button")).find(
        (btn) => btn.textContent === "Создать",
      );
      expect(createBtn).toBeTruthy();
      createBtn!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    await expect(result).resolves.toBe("Матан");
  });

  it("returns null on Cancel", async () => {
    const result = new Promise<string | null>((resolve) => {
      const modal = new DeckNameModal({} as never, resolve);
      modal.open();
      const cancelBtn = Array.from(modal.contentEl.querySelectorAll("button")).find(
        (btn) => btn.textContent === "Отмена",
      );
      cancelBtn!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    await expect(result).resolves.toBeNull();
  });

  it("submits on Enter key", async () => {
    const result = new Promise<string | null>((resolve) => {
      const modal = new DeckNameModal({} as never, resolve);
      modal.open();
      const input = modal.contentEl.querySelector("input")!;
      input.value = "Алгебра";
      input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });

    await expect(result).resolves.toBe("Алгебра");
  });

  it("returns null when closed without submit", async () => {
    let modal!: DeckNameModal;
    const result = new Promise<string | null>((resolve) => {
      modal = new DeckNameModal({} as never, resolve);
      modal.open();
    });
    modal.close();
    await expect(result).resolves.toBeNull();
  });
});

describe("DeckSelectModal", () => {
  it("returns add when create-deck button is clicked", async () => {
    const result = new Promise((resolve) => {
      const modal = new DeckSelectModal({} as never, [{ id: 1, name: "Матан" }], resolve);
      modal.open();
      const addBtn = Array.from(modal.contentEl.querySelectorAll("button")).find(
        (btn) => btn.textContent === "+ Добавить колоду",
      );
      addBtn!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    await expect(result).resolves.toBe("add");
  });
});
