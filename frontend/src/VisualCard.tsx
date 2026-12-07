import { useEffect } from "react";
import { mediaForRecord } from "./media";

export interface Preview {
  src: string;
  title: string;
  timestamp?: string | null;
  speaker?: string | null;
}

function DocIcon() {
  return (
    <svg className="doc-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M7 3.5h7l5 5V20a1.5 1.5 0 0 1-1.5 1.5h-10.5A1.5 1.5 0 0 1 5.5 20V5A1.5 1.5 0 0 1 7 3.5z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
      />
      <path d="M14 3.5V9h5" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export function VisualCard({
  fileName,
  thumbnailUrl,
  assetType,
  title,
  page,
  timestamp,
  speaker,
  onOpen,
}: {
  fileName?: string;
  thumbnailUrl?: string | null;
  assetType?: string;
  title: string;
  page?: number | null;
  timestamp?: string | null;
  speaker?: string | null;
  onOpen: (preview: Preview) => void;
}) {
  const media = mediaForRecord(fileName, thumbnailUrl);
  if (media?.kind === "video" || assetType === "video") {
    const label = [timestamp, speaker].filter(Boolean).join(" · ");
    if (!media) {
      return label ? <p className="visual-meta">{label}</p> : null;
    }
    return (
      <button
        type="button"
        className="visual"
        onClick={() => onOpen({ src: media.src, title, timestamp, speaker })}
      >
        <img src={media.src} alt="" />
        {label && <span>{label}</span>}
      </button>
    );
  }
  if (media?.kind === "image" || assetType === "image") {
    if (!media) return null;
    return (
      <button type="button" className="visual" onClick={() => onOpen({ src: media.src, title })}>
        <img src={media.src} alt={title} />
      </button>
    );
  }
  if (assetType === "pdf" || page) {
    return (
      <p className="doc-mark">
        <DocIcon />
        <span>{page ? `Page ${page}` : "Document"}</span>
      </p>
    );
  }
  return null;
}

export function PreviewDialog({ preview, onClose }: { preview: Preview; onClose: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="preview-backdrop" role="presentation" onClick={onClose}>
      <div
        className="preview"
        role="dialog"
        aria-modal="true"
        aria-label={preview.title}
        onClick={(event) => event.stopPropagation()}
      >
        <button className="btn btn-secondary" type="button" onClick={onClose}>
          Close
        </button>
        <img src={preview.src} alt={preview.title} />
        <p>
          {preview.title}
          {preview.timestamp ? ` · ${preview.timestamp}` : ""}
          {preview.speaker ? ` · ${preview.speaker}` : ""}
        </p>
      </div>
    </div>
  );
}
