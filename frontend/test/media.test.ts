import assert from "node:assert/strict";
import test from "node:test";

import { mediaFor } from "../src/media.ts";

test("known videos and images resolve by exact file name", () => {
  assert.equal(mediaFor("kstream_v_vorex.json")?.src, "/media/kstream_v_vorex.webp");
  assert.equal(mediaFor("kstream_v_vorex.json")?.kind, "video");
  assert.equal(mediaFor("neuro_linker_diagram.json")?.kind, "image");
  assert.equal(mediaFor("plating_layering_schema.json")?.src, "/media/plating_layering_schema.webp");
});

test("files outside the table and empty names have no thumbnail", () => {
  assert.equal(mediaFor("nuvia_lowdose.json"), null);
  assert.equal(mediaFor("thumb_k_stream.png"), null);
  assert.equal(mediaFor(""), null);
  assert.equal(mediaFor(undefined), null);
});
