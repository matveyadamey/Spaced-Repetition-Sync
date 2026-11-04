import { describe, expect, it } from "vitest";

import { SERVER_URL } from "./config";

describe("SERVER_URL smoke", () => {
  it(
    "pings /health and expects ok",
    async () => {
      const url = `${SERVER_URL.replace(/\/$/, "")}/health`;
      const response = await fetch(url, {
        method: "GET",
        headers: { Accept: "application/json" },
      });

      expect(response.status, `GET ${url}`).toBe(200);

      const body = (await response.json()) as { status?: string };
      expect(body.status).toBe("ok");
    },
    15_000,
  );
});
