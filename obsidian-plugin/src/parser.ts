export interface ParsedCard {
  question: string;
  answer: string;
  source_file: string;
}

/**
 * Parse one block into a card. The question ends at the first delimiter after a '?',
 * so a delimiter inside the question text (std::vector) does not split it.
 */
function parseBlock(block: string, delimiter: string, sourceFile: string): ParsedCard | null {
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

function splitBlocks(content: string): string[] {
  return content
    .split(/\n\s*\n+/)
    .map((block) => block.trim())
    .filter(Boolean);
}

/**
 * Extract Q&A cards from markdown text.
 * A card is valid only if the question part contains '?'.
 * Cards are separated by one or more blank lines.
 */
export function parseCards(content: string, delimiter: string, sourceFile: string): ParsedCard[] {
  if (!delimiter) {
    return [];
  }
  const cards: ParsedCard[] = [];
  for (const block of splitBlocks(content)) {
    const card = parseBlock(block, delimiter, sourceFile);
    if (card) {
      cards.push(card);
    }
  }
  return cards;
}

/** Count blocks that contain the delimiter but did not become a card. */
export function countSkippedBlocks(content: string, delimiter: string): number {
  if (!delimiter) {
    return 0;
  }
  return splitBlocks(content).filter(
    (block) => block.includes(delimiter) && !parseBlock(block, delimiter, ""),
  ).length;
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
