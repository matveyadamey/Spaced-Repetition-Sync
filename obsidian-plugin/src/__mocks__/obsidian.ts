type CreateElOptions = {
  text?: string;
  cls?: string;
  attr?: Record<string, string>;
};

function installCreateEl(el: HTMLElement) {
  const proto = el as HTMLElement & {
    createEl: (tag: string, options?: CreateElOptions) => HTMLElement;
    createDiv: (options?: CreateElOptions) => HTMLDivElement;
    empty: () => void;
  };

  proto.empty = () => {
    el.replaceChildren();
  };

  proto.createEl = (tag: string, options: CreateElOptions = {}) => {
    const child = document.createElement(tag);
    if (options.text) {
      child.textContent = options.text;
    }
    if (options.cls) {
      child.className = options.cls;
    }
    if (options.attr) {
      for (const [key, value] of Object.entries(options.attr)) {
        child.setAttribute(key, value);
      }
    }
    installCreateEl(child);
    el.appendChild(child);
    return child;
  };

  proto.createDiv = (options: CreateElOptions = {}) =>
    proto.createEl("div", options) as HTMLDivElement;
}

export class App {}

export class Modal {
  contentEl: HTMLElement;

  constructor(_app: unknown) {
    this.contentEl = document.createElement("div");
    installCreateEl(this.contentEl);
  }

  open() {
    this.onOpen();
  }

  close() {
    this.onClose();
  }

  onOpen() {}
  onClose() {}
}
