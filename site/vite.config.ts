import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";

/** src/tokens.json is the only place a colour or size is defined. CSS reads it through here. */
function tokens(): Plugin {
  const file = resolve(import.meta.dirname, "src/tokens.json");
  const id = "virtual:tokens.css";
  return {
    name: "tokens",
    resolveId: (source) => (source === id ? `\0${id}` : null),
    load(source) {
      if (source !== `\0${id}`) return null;
      this.addWatchFile(file);
      const all = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
      const kebab = (s: string) => s.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
      const lines: string[] = [];
      for (const [group, unit] of [["color", ""], ["space", "px"], ["type", "px"]] as const) {
        for (const [name, value] of Object.entries(all[group] as Record<string, string | number>))
          lines.push(`--${group}-${kebab(name)}: ${value}${unit};`);
      }
      lines.push(`--measure: ${String(all.measure)}px;`);
      return `:root {\n${lines.join("\n")}\n}`;
    },
  };
}

const NAV = [
  ["", "Tomorrow"],
  ["record/", "Record"],
  ["4cp/", "4CP"],
  ["backtest/", "Backtest"],
  ["uri/", "Uri 2021"],
  ["method/", "Method"],
] as const;

/** The header is the same on every page, so it is written once. */
function header(): Plugin {
  return {
    name: "header",
    transformIndexHtml: (html, { path }) => {
      const base = "/hourending/";
      const here = path.replace(/^\//, "").replace(/index\.html$/, "");
      const links = NAV.map(
        ([to, text]) =>
          `<a href="${base}${to}"${to === here ? ' aria-current="page"' : ""}>${text}</a>`,
      ).join("\n      ");
      return html.replace(
        "<!-- header -->",
        `<a class="skip" href="#main">Skip to content</a>
  <header class="site">
    <a class="name" href="${base}">hourending</a>
    <nav aria-label="Pages">
      ${links}
    </nav>
  </header>`,
      );
    },
  };
}

const page = (path: string) => resolve(import.meta.dirname, path);

export default defineConfig({
  base: "/hourending/",
  plugins: [tokens(), header()],
  server: { host: "127.0.0.1" },
  build: {
    target: "es2023",
    assetsInlineLimit: 0,
    rolldownOptions: {
      input: {
        forecast: page("index.html"),
        record: page("record/index.html"),
        fourcp: page("4cp/index.html"),
        backtest: page("backtest/index.html"),
        uri: page("uri/index.html"),
        method: page("method/index.html"),
        kit: page("kit/index.html"),
      },
    },
  },
});
