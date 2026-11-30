import { describe, expect, it } from "vitest";
import { STATUSES } from "./types";

describe("STATUSES", () => {
  it("defines the four pipeline statuses in order", () => {
    expect(STATUSES.map((s) => s.key)).toEqual(["backlog", "todo", "in_progress", "done"]);
  });
});
