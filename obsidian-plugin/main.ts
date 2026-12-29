import { App, Notice, Plugin, PluginSettingTab, Setting, TFile } from "obsidian";

import { SERVER_URL } from "./src/config";
import {
  NO_DECK_LABEL,
  openConfirmEmptySyncModal,
  openDeckNameModal,
  openDeckSelectModal,
  type DeckPickResult,
} from "./src/deck-modals";
import { countSkippedBlocks, dedupeByQuestion, parseCards } from "./src/parser";
import {
  SyncError,
  createDeck,
  fetchDecks,
  formatSyncNotice,
  syncCards,
} from "./src/sync";

interface SpacedRepetitionSettings {
  token: string;
  delimiter: string;
  autoSyncOnStartup: boolean;
  serverUrl: string;
  noteDecks: Record<string, string | null>;
}

const DEFAULT_SETTINGS: SpacedRepetitionSettings = {
  token: "",
  delimiter: "::",
  autoSyncOnStartup: false,
  serverUrl: "",
  noteDecks: {},
};

export default class SpacedRepetitionPlugin extends Plugin {
  settings: SpacedRepetitionSettings = DEFAULT_SETTINGS;

  async onload() {
    await this.loadSettings();

    this.addCommand({
      id: "sync-cards-to-server",
      name: "Отправить карточки на сервер",
      callback: () => {
        void this.runSync();
      },
    });

    this.addSettingTab(new SpacedRepetitionSettingTab(this.app, this));

    if (this.settings.autoSyncOnStartup) {
      this.app.workspace.onLayoutReady(() => {
        void this.runSync(true);
      });
    }
  }

  chooseDeck(
    decks: Parameters<typeof openDeckSelectModal>[1],
    lastDeck?: string | null,
  ): Promise<DeckPickResult> {
    return openDeckSelectModal(this.app, decks, lastDeck);
  }

  askDeckName(): Promise<string | null> {
    return openDeckNameModal(this.app);
  }

  async runSync(fromStartup = false) {
    if (!this.settings.token.trim()) {
      new Notice("Укажите токен в настройках плагина.");
      return;
    }

    const active = this.app.workspace.getActiveFile();
    if (!(active instanceof TFile) || active.extension !== "md") {
      if (!fromStartup) {
        new Notice("Откройте Markdown-заметку для синхронизации.");
      }
      return;
    }

    try {
      const token = this.settings.token.trim();
      const serverUrl = this.settings.serverUrl.trim() || SERVER_URL;
      const savedDeck = this.settings.noteDecks[active.path];
      let deckName: string | null = null;

      if (fromStartup) {
        // Автосинхронизация не открывает окна: заметку без сохранённой колоды пропускаем.
        if (savedDeck === undefined) {
          return;
        }
        deckName = savedDeck;
      } else {
        new Notice("Загрузка списка колод…");
        let decks = await fetchDecks(serverUrl, token);

        while (true) {
          const choice = await this.chooseDeck(decks, savedDeck);
          if (choice === "cancelled") {
            new Notice("Синхронизация отменена.");
            return;
          }
          if (choice === "add") {
            const newName = await this.askDeckName();
            if (!newName) {
              continue;
            }
            const created = await createDeck(serverUrl, token, newName);
            new Notice(`Колода создана: ${created.name}`);
            decks = await fetchDecks(serverUrl, token);
            deckName = created.name;
            break;
          }
          deckName = choice;
          break;
        }
      }

      const content = await this.app.vault.read(active);
      const cards = dedupeByQuestion(
        parseCards(content, this.settings.delimiter, active.path),
      );

      let allowEmpty = false;
      if (cards.length === 0) {
        if (fromStartup) {
          return;
        }
        allowEmpty = await openConfirmEmptySyncModal(this.app, active.path);
        if (!allowEmpty) {
          new Notice("Синхронизация отменена.");
          return;
        }
      }

      const deckLabel = deckName ?? NO_DECK_LABEL;
      new Notice(`Отправка ${cards.length} карточек в «${deckLabel}»…`);

      const result = await syncCards(serverUrl, token, active.path, deckName, cards, allowEmpty);
      this.settings.noteDecks[active.path] = deckName;
      await this.saveSettings();
      const skipped = countSkippedBlocks(content, this.settings.delimiter);
      new Notice(formatSyncNotice(result, skipped), 10000);
    } catch (error) {
      if (error instanceof SyncError) {
        new Notice(error.message, 10000);
      } else {
        const detail = error instanceof Error ? error.message : String(error);
        new Notice(`Ошибка синхронизации: ${detail}`, 10000);
      }
      console.error(error);
    }
  }

  async loadSettings() {
    this.settings = Object.assign({}, DEFAULT_SETTINGS, await this.loadData());
  }

  async saveSettings() {
    await this.saveData(this.settings);
  }
}

class SpacedRepetitionSettingTab extends PluginSettingTab {
  plugin: SpacedRepetitionPlugin;

  constructor(app: App, plugin: SpacedRepetitionPlugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display(): void {
    const { containerEl } = this;
    containerEl.empty();
    containerEl.createEl("h2", { text: "Spaced Repetition Sync" });

    new Setting(containerEl)
      .setName("Server URL")
      .setDesc("Оставьте пустым для основного сервера. Для Apps Script вставьте URL развёрнутого Web App.")
      .addText((text) =>
        text
          .setPlaceholder("https://script.google.com/macros/s/.../exec")
          .setValue(this.plugin.settings.serverUrl)
          .onChange(async (value) => {
            this.plugin.settings.serverUrl = value.trim();
            await this.plugin.saveSettings();
          }),
      );

    new Setting(containerEl)
      .setName("Token")
      .setDesc("Токен из Telegram-бота: кнопка «Получить новый токен»")
      .addText((text) =>
        text
          .setPlaceholder("Вставьте токен")
          .setValue(this.plugin.settings.token)
          .onChange(async (value) => {
            this.plugin.settings.token = value.trim();
            await this.plugin.saveSettings();
          }),
      );

    new Setting(containerEl)
      .setName("Delimiter")
      .setDesc("Разделитель между вопросом и ответом в карточках")
      .addText((text) =>
        text
          .setPlaceholder("::")
          .setValue(this.plugin.settings.delimiter)
          .onChange(async (value) => {
            this.plugin.settings.delimiter = value || "::";
            await this.plugin.saveSettings();
          }),
      );

    new Setting(containerEl)
      .setName("Automatic synchronization on startup")
      .setDesc("Автосинхронизация открытой заметки при запуске Obsidian")
      .addToggle((toggle) =>
        toggle.setValue(this.plugin.settings.autoSyncOnStartup).onChange(async (value) => {
          this.plugin.settings.autoSyncOnStartup = value;
          await this.plugin.saveSettings();
        }),
      );
  }
}
