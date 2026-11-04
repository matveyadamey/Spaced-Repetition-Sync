export interface ParsedCard {
  question: string;
  answer: string;
  source_file: string;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Text between start:: and ::end. The first line holding only the delimiter divides it. */
function parseMarkedCard(body: string, delimiter: string, sourceFile: string): ParsedCard | null {
  const lines = body.split("\n");
  const dividerLine = lines.findIndex((line) => line.trim() === delimiter);

  let question: string;
  let answer: string;
  if (dividerLine !== -1) {
    question = lines.slice(0, dividerLine).join("\n");
    answer = lines.slice(dividerLine + 1).join("\n");
  } else {
    const divider = new RegExp(`\\s${escapeRegExp(delimiter)}\\s`).exec(body);
    if (!divider) {
      return null;
    }
    question = body.slice(0, divider.index);
    answer = body.slice(divider.index + divider[0].length);
  }

  question = question.trim();
  answer = answer.trim();
  return question && answer ? { question, answer, source_file: sourceFile } : null;
}

/**
 * Card without markers: one block, with '?' before the delimiter. The '?' tells a card
 * from ordinary text such as std::vector or an Obsidian field "key:: value".
 */
function parseUnmarkedBlock(block: string, delimiter: string, sourceFile: string): ParsedCard | null {
  let idx = block.indexOf(delimiter);
  while (idx !== -1) {
    const question = block.slice(0, idx).trim();
    if (question.includes("?")) {
      const answer = block.slice(idx + delimiter.length).trim();
      return answer ? { question, answer, source_file: sourceFile } : null;
    }
    idx = block.indexOf(delimiter, idx + delimiter.length);
  }
  return null;
}

/** Index of the line that closes the card opened at `start`, or -1 if it is not closed. */
function findClosingLine(lines: string[], start: number, opener: string, closer: string): number {
  for (let i = start; i < lines.length; i++) {
    if (i > start && lines[i].trimStart().startsWith(opener)) {
      return -1;
    }
    const line = lines[i].trimEnd();
    const closerAt = line.length - closer.length;
    const minAt = i === start ? lines[i].length - lines[i].trimStart().length + opener.length : 0;
    if (line.endsWith(closer) && closerAt >= minAt && (closerAt === 0 || /\s/.test(line[closerAt - 1]))) {
      return i;
    }
  }
  return -1;
}

function parseNote(
  content: string,
  delimiter: string,
  sourceFile: string,
): { cards: ParsedCard[]; skipped: number } {
  const cards: ParsedCard[] = [];
  let skipped = 0;
  if (!delimiter) {
    return { cards, skipped };
  }

  const opener = `start${delimiter}`;
  const closer = `${delimiter}end`;
  const lines = content.split("\n");
  let plainLines: string[] = [];

  const flushPlainLines = () => {
    for (const block of plainLines.join("\n").split(/\n\s*\n+/)) {
      const card = parseUnmarkedBlock(block, delimiter, sourceFile);
      if (card) {
        cards.push(card);
      } else if (block.includes(delimiter)) {
        skipped += 1;
      }
    }
    plainLines = [];
  };

  for (let i = 0; i < lines.length; i++) {
    if (!lines[i].trimStart().startsWith(opener)) {
      plainLines.push(lines[i]);
      continue;
    }

    flushPlainLines();
    const closing = findClosingLine(lines, i, opener, closer);
    if (closing === -1) {
      // Not closed: only this paragraph is lost, the cards after it still count.
      skipped += 1;
      while (i + 1 < lines.length && lines[i + 1].trim()) {
        i += 1;
      }
      continue;
    }

    const marked = lines.slice(i, closing + 1).join("\n").trim();
    const body = marked.slice(opener.length, marked.length - closer.length);
    const card = parseMarkedCard(body, delimiter, sourceFile);
    if (card) {
      cards.push(card);
    } else {
      skipped += 1;
    }
    i = closing;
  }
  flushPlainLines();

  return { cards, skipped };
}

/**
 * Extract Q&A cards from markdown text.
 * Everything from "start::" to "::end" is one card, with any text and blank lines.
 * Without these markers a card is one block with '?' before the delimiter.
 */
export function parseCards(content: string, delimiter: string, sourceFile: string): ParsedCard[] {
  return parseNote(content, delimiter, sourceFile).cards;
}

/** Count parts of the note that look like cards but did not become one. */
export function countSkippedBlocks(content: string, delimiter: string): number {
  return parseNote(content, delimiter, "").skipped;
}

export function dedupeByQuestion(cards: ParsedCard[]): ParsedCard[] {
  const seen = new Set<string>();
  const result: ParsedCard[] = [];
  for (const card of cards) {
    if (seen.has(card.question)) {
      continue;
    }
    seen.add(card.question);
    result.push(card);
  }
  return result;
}
