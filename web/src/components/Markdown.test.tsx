import { render } from "@testing-library/react";
import Markdown from "./Markdown";

const md = (text: string) => render(<Markdown text={text} />).container;
const all = (root: Element, selector: string) => Array.from(root.querySelectorAll(selector));
const texts = (root: Element, selector: string) => all(root, selector).map((el) => el.textContent?.trim());
const shown = (root: Element) => root.textContent ?? "";

/** An http(s) link must open in a new tab without giving the target access to this page. */
function expectExternal(a: Element) {
  expect(a.getAttribute("target")).toBe("_blank");
  expect(a.getAttribute("rel")).toBe("noopener noreferrer");
}

describe("Markdown elements", () => {
  it("renders bold, italic, strikethrough, inline code and blockquotes", () => {
    const c = md("**bold** and *italic* and ~~gone~~ and `x < 1`\n\n> quoted");
    expect(texts(c, "strong")).toEqual(["bold"]);
    expect(texts(c, "em")).toEqual(["italic"]);
    expect(texts(c, "del")).toEqual(["gone"]);
    expect(texts(c, "code")).toEqual(["x < 1"]);
    expect(texts(c, "blockquote")).toEqual(["quoted"]);
  });

  it("renders nested bullet and numbered lists", () => {
    const c = md("- outer\n  - inner\n\nbetween\n\n1. first\n   1. nested");
    expect(texts(c, "ul ul > li")).toEqual(["inner"]);
    expect(texts(c, "ol ol > li")).toEqual(["nested"]);
    expect(all(c, "ul > li")).toHaveLength(2);
    expect(all(c, "ol > li")).toHaveLength(2);
  });

  it("renders tables", () => {
    const c = md("| Name | Qty |\n| --- | --- |\n| nut | 4 |\n| bolt | 9 |");
    expect(texts(c, "table th")).toEqual(["Name", "Qty"]);
    expect(texts(c, "table td")).toEqual(["nut", "4", "bolt", "9"]);
  });

  it("renders task lists as disabled checkboxes with the source's state", () => {
    const c = md("- [x] done\n- [ ] todo");
    const boxes = all(c, 'li input[type="checkbox"]') as HTMLInputElement[];
    expect(boxes.map((b) => [b.checked, b.disabled])).toEqual([
      [true, true],
      [false, true],
    ]);
    expect(shown(c)).not.toContain("[x]");
  });

  it("renders fenced code with its whitespace, keeping HTML and entities in it literal", () => {
    const c = md("```\nif a:\n    <b>x</b>  &amp;\n\n    **no**\n```");
    expect(c.querySelector("pre > code")?.textContent).toBe("if a:\n    <b>x</b>  &amp;\n\n    **no**\n");
    expect(c.querySelector("b, strong")).toBeNull();
  });

  it("renders # as h3 and so on, capped at h6", () => {
    const c = md("# one\n\n## two\n\n### three\n\n#### four\n\n##### five\n\n###### six\n\nsetext\n===");
    expect(all(c, "h1, h2, h3, h4, h5, h6").map((h) => `${h.tagName} ${h.textContent}`)).toEqual([
      "H3 one",
      "H4 two",
      "H5 three",
      "H6 four",
      "H6 five",
      "H6 six",
      "H3 setext",
    ]);
  });

  it("keeps a single line break visible", () => {
    const c = md("first line\nsecond line");
    expect(all(c, "br")).toHaveLength(1);
    expect(shown(c)).toContain("first line");
    expect(shown(c)).toContain("second line");
  });

  it("does not treat a single tilde as strikethrough", () => {
    const c = md("~50~ or ~60~, not ~~70~~");
    expect(texts(c, "del")).toEqual(["70"]);
    expect(shown(c)).toContain("~50~ or ~60~");
  });
});

describe("Markdown raw HTML", () => {
  it("shows inline HTML as literal text", () => {
    const c = md("**go** <script>alert(1)</script> <b>x</b> story <id> here");
    expect(texts(c, "strong")).toEqual(["go"]);
    expect(c.querySelector("script, b, id")).toBeNull();
    for (const literal of ["<script>alert(1)</script>", "<b>x</b>", "story <id> here"]) {
      expect(shown(c)).toContain(literal);
    }
  });

  it("shows block HTML and comments as literal text, line by line", () => {
    const c = md("# T\n\n<section>\nhello\n</section>\n\n<!-- hidden note -->\n\n<img src=x onerror=alert(1)>");
    expect(texts(c, "h3")).toEqual(["T"]);
    expect(c.querySelector("section, img")).toBeNull();
    expect(c.querySelector("br")).toBeTruthy();
    for (const literal of ["<section>", "hello", "</section>", "<!-- hidden note -->", "<img src=x onerror=alert(1)>"]) {
      expect(shown(c)).toContain(literal);
    }
  });
});

describe("Markdown links", () => {
  it.each(["http://example.com/a", "https://example.com/a?b=1#c", "HTTPS://example.com/A"])("links %s in a new tab", (url) => {
    const a = md(`[site](${url})`).querySelector("a")!;
    expect(a).toBeTruthy();
    expect(a.textContent).toBe("site");
    expect(a.getAttribute("href")?.toLowerCase()).toBe(url.toLowerCase());
    expectExternal(a);
  });

  it("links a bare URL", () => {
    const c = md("see https://example.com/page for more");
    const a = c.querySelector("a")!;
    expect(a).toBeTruthy();
    expect(a.textContent).toBe("https://example.com/page");
    expect(a.getAttribute("href")).toBe("https://example.com/page");
    expectExternal(a);
  });

  it("links a mailto: target", () => {
    const a = md("[write](mailto:ann@example.com)").querySelector("a")!;
    expect(a).toBeTruthy();
    expect(a.textContent).toBe("write");
    expect(a.getAttribute("href")).toBe("mailto:ann@example.com");
  });

  it.each([
    "javascript:alert(1)",
    "JavaScript:alert(1)",
    "data:text/plain,hi",
    "/stories/1",
    "page.md",
    "#anchor",
    "//example.com/x",
    "ftp://example.com/f",
  ])("does not link %s, but shows the text and the target", (target) => {
    const c = md(`[click](${target})`);
    expect(c.querySelector("a")).toBeNull();
    expect(shown(c)).toContain(`click (${target})`);
  });
});

describe("Markdown images", () => {
  it.each(["https://example.com/d.png", "data:text/plain,hi", "pics/d.png"])("loads no image from %s, showing alt text and URL", (url) => {
    const c = md(`**see** ![diagram](${url})`);
    expect(texts(c, "strong")).toEqual(["see"]);
    expect(c.querySelector("img")).toBeNull();
    expect(shown(c)).toContain("diagram");
    expect(shown(c)).toContain(url);
  });

  it("loads no image inside a link, and keeps the link", () => {
    const c = md("[![logo](https://example.com/l.png)](https://example.org/home)");
    expect(c.querySelector("img")).toBeNull();
    expect(c.querySelector('a[href="https://example.org/home"]')).toBeTruthy();
    expect(shown(c)).toContain("logo");
    expect(shown(c)).toContain("https://example.com/l.png");
  });
});
