import assert from "node:assert/strict";
import test from "node:test";

import { preparedQuery } from "../src/searchQuery.ts";

test("a suggested question is the query that gets sent", () => {
  const chip = "  What are the key points of Nuvia: Peace of Mind?  ";
  assert.equal(preparedQuery(chip), "What are the key points of Nuvia: Peace of Mind?");
});

test("blank text stays blank so the caller can skip the request", () => {
  assert.equal(preparedQuery("   "), "");
});
