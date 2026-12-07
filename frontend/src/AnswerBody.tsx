import { ReactNode } from "react";
import ReactMarkdown from "react-markdown";

function citationNodes(text: string, onCite?: (n: number) => void): ReactNode[] {
  const nodes: ReactNode[] = [];
  let buffer = "";
  let index = 0;
  let key = 0;
  const flush = () => {
    if (!buffer) return;
    nodes.push(buffer);
    buffer = "";
  };
  while (index < text.length) {
    if (text[index] === "[") {
      const end = text.indexOf("]", index + 1);
      if (end > index + 1) {
        const inner = text.slice(index + 1, end);
        const asNumber = Number(inner);
        if (inner !== "" && String(asNumber) === inner && asNumber >= 1) {
          flush();
          const cite = asNumber;
          nodes.push(
            <button
              key={`cite-${key}`}
              type="button"
              className="cite-chip"
              onClick={() => onCite?.(cite)}
            >
              [{inner}]
            </button>,
          );
          key += 1;
          index = end + 1;
          continue;
        }
      }
    }
    buffer += text[index];
    index += 1;
  }
  flush();
  return nodes;
}

function withCitations(children: ReactNode, onCite?: (n: number) => void) {
  if (typeof children === "string") return citationNodes(children, onCite);
  if (!Array.isArray(children)) return children;
  return children.map((child, index) =>
    typeof child === "string" ? <span key={index}>{citationNodes(child, onCite)}</span> : child,
  );
}

export function AnswerBody({ text, onCite }: { text: string; onCite?: (n: number) => void }) {
  return (
    <div className="answer">
      <ReactMarkdown
        skipHtml
        components={{
          a: ({ children }) => <span>{children}</span>,
          img: () => null,
          p: ({ children }) => <p>{withCitations(children, onCite)}</p>,
          li: ({ children }) => <li>{withCitations(children, onCite)}</li>,
          strong: ({ children }) => <strong>{withCitations(children, onCite)}</strong>,
          em: ({ children }) => <em>{withCitations(children, onCite)}</em>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
