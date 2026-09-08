import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const root = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      // obsidian ships types only (empty "main"); point tests at a local stub.
      obsidian: path.resolve(root, "src/__mocks__/obsidian.ts"),
    },
  },
  test: {
    include: ["src/**/*.test.ts"],
  },
});
