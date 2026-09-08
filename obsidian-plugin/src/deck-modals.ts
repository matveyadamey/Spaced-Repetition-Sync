import { App, Modal } from "obsidian";

import { normalizeDeckName } from "./deck-name";
import type { DeckInfo } from "./sync";

export const NO_DECK_LABEL = "без колоды";

export type DeckPickResult = "cancelled" | "add" | string | null;

export class DeckSelectModal extends Modal {
  private settled = false;

  constructor(
    app: App,
    private readonly decks: DeckInfo[],
    private readonly onResult: (result: DeckPickResult) => void,
  ) {
    super(app);
  }

  private finish(result: DeckPickResult) {
    if (this.settled) {
      return;
    }
    this.settled = true;
    this.close();
    this.onResult(result);
  }

  onOpen() {
    const { contentEl } = this;
    contentEl.empty();
    contentEl.createEl("h2", { text: "Выберите колоду" });
    contentEl.createEl("p", {
      text: "Карточки из открытой заметки будут сохранены в выбранную колоду.",
    });

    const list = contentEl.createDiv({ cls: "spaced-rep-deck-list" });

    const addButton = (label: string, result: DeckPickResult) => {
      const btn = list.createEl("button", { text: label, cls: "spaced-rep-deck-btn" });
      btn.addEventListener("click", () => this.finish(result));
    };

    addButton(NO_DECK_LABEL, null);
    for (const deck of this.decks) {
      addButton(deck.name, deck.name);
    }
    addButton("+ Добавить колоду", "add");
  }

  onClose() {
    this.contentEl.empty();
    if (!this.settled) {
      this.settled = true;
      this.onResult("cancelled");
    }
  }
}

/** Obsidian-safe replacement for window.prompt — Electron blocks prompt(). */
export class DeckNameModal extends Modal {
  private settled = false;
  private inputEl!: HTMLInputElement;

  constructor(
    app: App,
    private readonly onResult: (name: string | null) => void,
  ) {
    super(app);
  }

  private finish(name: string | null) {
    if (this.settled) {
      return;
    }
    this.settled = true;
    this.close();
    this.onResult(name);
  }

  private submit() {
    this.finish(normalizeDeckName(this.inputEl.value));
  }

  onOpen() {
    const { contentEl } = this;
    contentEl.empty();
    contentEl.createEl("h2", { text: "Новая колода" });
    contentEl.createEl("p", { text: "Введите название колоды." });

    this.inputEl = contentEl.createEl("input", {
      cls: "spaced-rep-deck-name-input",
      attr: {
        type: "text",
        placeholder: "Например: Матан",
      },
    });
    this.inputEl.addEventListener("keydown", (event: KeyboardEvent) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.submit();
      }
    });

    const actions = contentEl.createDiv({ cls: "spaced-rep-deck-name-actions" });
    const cancelBtn = actions.createEl("button", { text: "Отмена" });
    cancelBtn.addEventListener("click", () => this.finish(null));

    const createBtn = actions.createEl("button", {
      text: "Создать",
      cls: "mod-cta",
    });
    createBtn.addEventListener("click", () => this.submit());

    window.setTimeout(() => this.inputEl.focus(), 0);
  }

  onClose() {
    this.contentEl.empty();
    if (!this.settled) {
      this.settled = true;
      this.onResult(null);
    }
  }
}

export function openDeckSelectModal(app: App, decks: DeckInfo[]): Promise<DeckPickResult> {
  return new Promise((resolve) => {
    new DeckSelectModal(app, decks, resolve).open();
  });
}

export function openDeckNameModal(app: App): Promise<string | null> {
  return new Promise((resolve) => {
    new DeckNameModal(app, resolve).open();
  });
}
