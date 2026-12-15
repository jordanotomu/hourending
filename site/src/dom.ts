/** Building HTML without a framework, and the number formats every page shares. */

export function h<K extends keyof HTMLElementTagNameMap>(
  name: K,
  attributes: Record<string, string> = {},
  ...children: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

export function find<T extends HTMLElement>(selector: string): T {
  const node = document.querySelector<T>(selector);
  if (!node) throw new Error(`page has no ${selector}`);
  return node;
}

/** GW with one decimal. */
export const gw = (value: number): string => value.toFixed(1);

/** A signed figure with a real minus sign. */
export const signed = (value: number, digits = 1): string => {
  const text = Math.abs(value).toFixed(digits);
  if (Number(text) === 0) return text;
  return `${value < 0 ? "−" : "+"}${text}`;
};

export const percent = (value: number, digits = 2): string => `${value.toFixed(digits)}%`;

export interface Column<T> {
  head: string;
  cell: (row: T) => string | Node;
  /** Text columns align left; figures align right on their decimal. */
  text?: boolean;
}

export function table<T>(caption: string, columns: Column<T>[], rows: T[], strong?: (row: T) => boolean) {
  const cell = (tag: "th" | "td", column: Column<T>, content: string | Node, scope?: string) =>
    h(tag, { ...(column.text ? { class: "text" } : {}), ...(scope ? { scope } : {}) }, content);
  return h(
    "div",
    { class: "table", tabindex: "0", role: "region", "aria-label": caption },
    h(
      "table",
      {},
      h("caption", {}, caption),
      h("thead", {}, h("tr", {}, ...columns.map((c) => cell("th", c, c.head, "col")))),
      h(
        "tbody",
        {},
        ...rows.map((row) =>
          h(
            "tr",
            strong?.(row) ? { class: "strong" } : {},
            ...columns.map((c, i) => (i === 0 ? cell("th", c, c.cell(row), "row") : cell("td", c, c.cell(row)))),
          ),
        ),
      ),
    ),
  );
}

/** Run a page, and if its data is missing say so where the content would have been. */
export async function start(main: () => Promise<void>): Promise<void> {
  try {
    await main();
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    find("main").append(
      h("p", { class: "problem", role: "alert" }, `This page could not load its data (${reason}). Reload to try again.`),
    );
    console.error(error);
  }
}
