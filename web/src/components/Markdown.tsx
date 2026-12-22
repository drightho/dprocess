import ReactMarkdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

/** The parts of a Markdown syntax tree node that htmlAsText needs. */
type Node = { type: string; value?: string; children?: Node[] };

// Nodes whose children are blocks, so HTML found there needs a paragraph of its own.
const BLOCK_PARENTS = ["root", "blockquote", "listItem", "footnoteDefinition"];

/** Turns raw HTML (comments too) into literal text, keeping its line breaks. */
function htmlAsText() {
  const visit = (node: Node) => {
    node.children = node.children?.flatMap((child) => {
      if (child.type !== "html") {
        visit(child);
        return [child];
      }
      const lines = (child.value ?? "")
        .split(/\r\n?|\n/)
        .flatMap((value, i) => [...(i > 0 ? [{ type: "break" }] : []), { type: "text", value }]);
      return BLOCK_PARENTS.includes(node.type) ? [{ type: "paragraph", children: lines }] : lines;
    });
  };
  return visit;
}

// The page's own headings are h1 and h2, so headings in a field start at h3.
const components: Components = {
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h4>{children}</h4>,
  h3: ({ children }) => <h5>{children}</h5>,
  h4: ({ children }) => <h6>{children}</h6>,
  h5: ({ children }) => <h6>{children}</h6>,
  h6: ({ children }) => <h6>{children}</h6>,
  // Only absolute web and mail targets become links; any other is spelled out.
  a: ({ href = "", title, children }) => {
    const web = /^https?:\/\//i.test(href);
    if (!web && !/^mailto:/i.test(href)) {
      return (
        <>
          {children} ({href})
        </>
      );
    }
    return (
      <a href={href} title={title} {...(web && { target: "_blank", rel: "noopener noreferrer" })}>
        {children}
      </a>
    );
  },
  // Images are never loaded.
  img: ({ src, alt }) => (
    <>
      {alt} ({typeof src === "string" ? src : ""})
    </>
  ),
  table: ({ children }) => (
    <div className="table-scroll">
      <table>{children}</table>
    </div>
  ),
};

/** Renders a description or acceptance criteria written in Markdown (display only). */
export default function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[[remarkGfm, { singleTilde: false }], remarkBreaks, htmlAsText]}
        components={components}
        // The default empties an unsafe target; the components above need to see it.
        urlTransform={(url) => url}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
