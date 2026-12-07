// Explicit asset-file to frontend image map. Unknown names have no thumbnail.
export const MEDIA_BY_FILE: Record<string, { src: string; kind: "video" | "image" }> = {
  "synthetic_sinew_demo.json": { src: "/media/synthetic_sinew_demo.webp", kind: "video" },
  "spinal_bridge_case_study.json": { src: "/media/spinal_bridge_case_study.webp", kind: "video" },
  "hexenon_x_impact_test.json": { src: "/media/hexenon_x_impact_test.webp", kind: "video" },
  "kstream_v_vorex.json": { src: "/media/kstream_v_vorex.webp", kind: "video" },
  "sentilink_ai_speed.json": { src: "/media/sentilink_ai_speed.webp", kind: "video" },
  "neuro_linker_diagram.json": { src: "/media/neuro_linker_diagram.webp", kind: "image" },
  "plating_layering_schema.json": { src: "/media/plating_layering_schema.webp", kind: "image" },
};

export function mediaFor(fileName: string | undefined | null) {
  if (!fileName) return null;
  return MEDIA_BY_FILE[fileName] ?? null;
}

export function mediaForRecord(fileName: string | undefined | null, thumbnailUrl: string | undefined | null) {
  const fromFile = mediaFor(fileName);
  if (fromFile) return fromFile;
  if (!thumbnailUrl) return null;
  for (const item of Object.values(MEDIA_BY_FILE)) {
    if (item.src === thumbnailUrl) return item;
  }
  return null;
}
