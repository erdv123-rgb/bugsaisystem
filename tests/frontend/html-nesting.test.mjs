import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../", import.meta.url));

function tsxFiles(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? tsxFiles(path) : path.endsWith(".tsx") ? [path] : [];
  });
}

// The browser closes a <p> at the first block element inside it, so the server's HTML and
// React's tree differ and hydration fails ("<p> cannot contain a nested <div>").
const BLOCK = /<(div|ul|ol|li|table|section|form|dialog|h[1-6]|p|dl|details|fieldset|figure|header|footer|nav|aside|pre|blockquote|hr)[\s>/]/;
// Components may render block content (DeleteProjectButton brings a <dialog>); Link is an <a>.
const COMPONENT = /<(?!Link[\s>/])[A-Z]\w*[\s>/]/;

describe("HTML nesting in the pages and components", () => {
  it("puts no block element or component inside a <p>", () => {
    const problems = [];
    for (const file of tsxFiles(join(root, "src"))) {
      // Comments may name tags ("a <p> may not hold a <dialog>"); blank them, keeping the line numbers.
      const blank = (comment) => comment.replace(/[^\n]/g, " ");
      const text = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, blank).replace(/^\s*\/\/.*$/gm, blank);
      for (const match of text.matchAll(/<p(?=[\s>])[^>]*>([\s\S]*?)<\/p>/g)) {
        if (BLOCK.test(match[1]) || COMPONENT.test(match[1])) {
          problems.push(`${relative(root, file)}:${text.slice(0, match.index).split("\n").length}`);
        }
      }
    }
    assert.deepEqual(problems, []);
  });
});
