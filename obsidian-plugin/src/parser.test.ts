import { describe, expect, it } from "vitest";
import { countSkippedBlocks, dedupeByQuestion, parseCards } from "./parser";

describe("parseCards", () => {
  it("parses single-line cards with default delimiter", () => {
    const cards = parseCards(
      "What is Python? :: A language\n\nWhat is SM-2? :: Algorithm",
      "::",
      "note.md",
    );
    expect(cards).toEqual([
      { question: "What is Python?", answer: "A language", source_file: "note.md" },
      { question: "What is SM-2?", answer: "Algorithm", source_file: "note.md" },
    ]);
  });

  it("parses multiline cards", () => {
    const cards = parseCards("Q line?\nmore\n::\nA line\nmore", "::", "a.md");
    expect(cards).toHaveLength(1);
    expect(cards[0].question).toBe("Q line?\nmore");
    expect(cards[0].answer).toBe("A line\nmore");
  });

  it("skips blocks without question mark", () => {
    const cards = parseCards("No mark :: answer", "::", "a.md");
    expect(cards).toEqual([]);
  });

  it("skips empty delimiter", () => {
    expect(parseCards("Q? :: A", "", "a.md")).toEqual([]);
  });

  it("requires both question and answer", () => {
    expect(parseCards("Only? ::", "::", "a.md")).toEqual([]);
    expect(parseCards(":: only answer", "::", "a.md")).toEqual([]);
  });
});

describe("delimiter inside the question", () => {
  it("keeps a card whose question contains the delimiter", () => {
    const cards = parseCards("Что такое std::vector? :: Контейнер", "::", "a.md");
    expect(cards).toHaveLength(1);
    expect(cards[0].question).toBe("Что такое std::vector?");
    expect(cards[0].answer).toBe("Контейнер");
  });

  it("keeps the delimiter inside the answer", () => {
    const cards = parseCards("Какой тип? :: std::vector", "::", "a.md");
    expect(cards[0].answer).toBe("std::vector");
  });
});

describe("cards between start:: and ::end", () => {
  it("does not need a question mark", () => {
    const cards = parseCards("start::\nнапиши heap sort\n::\nкод\n::end", "::", "a.md");
    expect(cards).toEqual([{ question: "напиши heap sort", answer: "код", source_file: "a.md" }]);
  });

  it("keeps blank lines in the question and the answer", () => {
    const content = "start::\nПервый абзац.\n\nВторой абзац.\n::\nОтвет.\n\nЕщё абзац.\n::end";
    const cards = parseCards(content, "::", "a.md");
    expect(cards[0].question).toBe("Первый абзац.\n\nВторой абзац.");
    expect(cards[0].answer).toBe("Ответ.\n\nЕщё абзац.");
  });

  it("keeps blank lines inside a code block", () => {
    const code = "```python\nx = 1\n\ny = 2\n```";
    const cards = parseCards(`start::\nЧто выведет код\n::\n${code}\n::end`, "::", "a.md");
    expect(cards[0].answer).toBe(code);
  });

  it("works on one line", () => {
    const cards = parseCards("start:: напиши heap sort :: код ::end", "::", "a.md");
    expect(cards[0].question).toBe("напиши heap sort");
    expect(cards[0].answer).toBe("код");
  });

  it("does not split on a delimiter inside words", () => {
    const content = "start::\nчто такое std::vector\n::\nиспользуй std::sort\n::end";
    const cards = parseCards(content, "::", "a.md");
    expect(cards[0].question).toBe("что такое std::vector");
    expect(cards[0].answer).toBe("используй std::sort");
  });

  it("keeps a question mark and a card-like line inside the answer", () => {
    const cards = parseCards("start::\nв\n::\nЗачем? :: так\n\nЕщё? :: да\n::end", "::", "a.md");
    expect(cards).toHaveLength(1);
    expect(cards[0].answer).toBe("Зачем? :: так\n\nЕщё? :: да");
  });

  it("does not need blank lines between cards", () => {
    const cards = parseCards("start::\nа\n::\nб\n::end\nstart::\nв\n::\nг\n::end", "::", "a.md");
    expect(cards.map((c) => c.question)).toEqual(["а", "в"]);
  });

  it("uses the configured delimiter", () => {
    const cards = parseCards("start;;\nа\n;;\nб\n\nв\n;;end", ";;", "a.md");
    expect(cards[0].answer).toBe("б\n\nв");
  });

  it("handles windows line endings", () => {
    const cards = parseCards("start::\r\nа\r\n::\r\nб\r\n::end\r\n", "::", "a.md");
    expect(cards).toEqual([{ question: "а", answer: "б", source_file: "a.md" }]);
  });

  it("keeps note order with unmarked cards", () => {
    const content = "Один? :: 1\n\nstart::\nдва\n::\n2\n::end\n\nТри? :: 3";
    expect(parseCards(content, "::", "a.md").map((c) => c.answer)).toEqual(["1", "2", "3"]);
  });
});

describe("broken marked cards", () => {
  it("skips a card without ::end but keeps the next cards", () => {
    const content = "start::\nа\n::\nб\n\nВторая? :: ответ";
    expect(parseCards(content, "::", "a.md").map((c) => c.question)).toEqual(["Вторая?"]);
    expect(countSkippedBlocks(content, "::")).toBe(1);
  });

  it("does not let an unclosed card take the end of the next one", () => {
    const content = "start::\nа\n::\nб\n\nstart::\nв\n::\nг\n::end";
    expect(parseCards(content, "::", "a.md").map((c) => c.question)).toEqual(["в"]);
    expect(countSkippedBlocks(content, "::")).toBe(1);
  });

  it("skips a card without a divider", () => {
    expect(parseCards("start::\nтолько текст\n::end", "::", "a.md")).toEqual([]);
    expect(countSkippedBlocks("start::\nтолько текст\n::end", "::")).toBe(1);
  });

  it("skips a card with an empty answer", () => {
    expect(countSkippedBlocks("start::\nвопрос\n::\n::end", "::")).toBe(1);
  });

  it("counts ::end without start::", () => {
    expect(countSkippedBlocks("Просто текст\n\n::end", "::")).toBe(1);
  });

  it("does not treat a word ending in ::end as the end", () => {
    const cards = parseCards("start::\nа\n::\nвызов foo::end\nдальше\n::end", "::", "a.md");
    expect(cards[0].answer).toBe("вызов foo::end\nдальше");
  });
});

describe("cards without markers stay the same", () => {
  it("still needs a question mark", () => {
    expect(parseCards("напиши heap sort :: код", "::", "a.md")).toEqual([]);
    expect(countSkippedBlocks("напиши heap sort :: код", "::")).toBe(1);
  });

  it("ignores obsidian inline fields", () => {
    expect(parseCards("key:: value", "::", "a.md")).toEqual([]);
  });

  it("still ends a card at a blank line", () => {
    const cards = parseCards("Вопрос? :: Ответ\n\nОбычный текст заметки", "::", "a.md");
    expect(cards[0].answer).toBe("Ответ");
  });

  it("keeps two multiline cards apart", () => {
    const cards = parseCards("Один?\n::\nА\n\nДва?\n::\nБ", "::", "a.md");
    expect(cards.map((c) => c.answer)).toEqual(["А", "Б"]);
  });
});

describe("countSkippedBlocks", () => {
  it("counts blocks with a delimiter that gave no card", () => {
    const content = "Хорошая? :: да\n\nБез знака :: нет\n\nПросто текст";
    expect(countSkippedBlocks(content, "::")).toBe(1);
  });
});

describe("dedupeByQuestion", () => {
  it("keeps first occurrence", () => {
    const result = dedupeByQuestion([
      { question: "Q?", answer: "1", source_file: "a.md" },
      { question: "Q?", answer: "2", source_file: "b.md" },
      { question: "Other?", answer: "3", source_file: "a.md" },
    ]);
    expect(result).toEqual([
      { question: "Q?", answer: "1", source_file: "a.md" },
      { question: "Other?", answer: "3", source_file: "a.md" },
    ]);
  });
});
