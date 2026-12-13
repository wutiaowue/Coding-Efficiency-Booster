/**
 * 轻量 Markdown 渲染（零依赖，仅用于 AI 回复展示）。
 *
 * 支持：标题、段落、换行、粗体/斜体/删除线、行内代码、代码块、有序/无序列表、
 * 引用、分割线、表格、http(s) 链接。所有输入先整体转义，再生成受控标签，
 * 不解析原始 HTML，链接仅允许 http/https。
 */

import { escapeHtml } from "./format.js?v=20261213-16";

const INLINE_CODE = /`([^`\n]+)`/g;
const CODE_PLACEHOLDER = /\u0000(\d+)\u0000/g;

function renderInline(raw) {
  const codeSpans = [];
  let text = String(raw ?? "").replace(INLINE_CODE, (_, code) => {
    codeSpans.push(code);
    return `\u0000${codeSpans.length - 1}\u0000`;
  });
  text = escapeHtml(text);
  text = text.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
  text = text.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  text = text.replace(
    /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g,
    (_, label, url) => `<a href="${url}" target="_blank" rel="noreferrer">${label}</a>`,
  );
  return text.replace(CODE_PLACEHOLDER, (_, index) => `<code>${escapeHtml(codeSpans[Number(index)])}</code>`);
}

function splitTableRow(line) {
  return line
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((cell) => cell.trim());
}

function isTableSeparator(line) {
  const trimmed = String(line || "").trim();
  return trimmed.includes("|") && /^[|\s:-]+$/.test(trimmed) && trimmed.includes("-");
}

export function renderMarkdown(source) {
  const lines = String(source ?? "").replace(/\r\n?/g, "\n").split("\n");
  const html = [];
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    html.push(`<p>${paragraph.map(renderInline).join("<br />")}</p>`);
    paragraph = [];
  };
  const flushList = () => {
    if (!list) return;
    const tag = list.ordered ? "ol" : "ul";
    html.push(`<${tag}>${list.items.map((item) => `<li>${renderInline(item)}</li>`).join("")}</${tag}>`);
    list = null;
  };
  const flushAll = () => {
    flushParagraph();
    flushList();
  };

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const trimmed = line.trim();

    if (/^```/.test(trimmed)) {
      flushAll();
      const codeLines = [];
      index += 1;
      while (index < lines.length && !/^```/.test(lines[index].trim())) {
        codeLines.push(lines[index]);
        index += 1;
      }
      html.push(`<pre class="ai-pre"><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
      continue;
    }

    if (!trimmed) {
      flushAll();
      continue;
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      flushAll();
      // 聊天气泡内标题层级整体下移，避免字号过大
      const level = Math.min(heading[1].length + 3, 6);
      html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushAll();
      html.push("<hr />");
      continue;
    }

    if (trimmed.includes("|") && isTableSeparator(lines[index + 1])) {
      flushAll();
      const header = splitTableRow(trimmed);
      const rows = [];
      let cursor = index + 2;
      while (cursor < lines.length && lines[cursor].trim().includes("|")) {
        rows.push(splitTableRow(lines[cursor].trim()));
        cursor += 1;
      }
      index = cursor - 1;
      html.push(
        '<div class="ai-table-wrap"><table class="ai-table"><thead><tr>' +
          header.map((cell) => `<th>${renderInline(cell)}</th>`).join("") +
          "</tr></thead><tbody>" +
          rows
            .map(
              (cells) =>
                `<tr>${cells.map((cell) => `<td>${renderInline(cell)}</td>`).join("")}</tr>`,
            )
            .join("") +
          "</tbody></table></div>",
      );
      continue;
    }

    if (/^>/.test(trimmed)) {
      flushAll();
      const quoteLines = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s*>\s?/, ""));
        index += 1;
      }
      index -= 1;
      html.push(
        `<blockquote>${quoteLines.map((item) => `<p>${renderInline(item)}</p>`).join("")}</blockquote>`,
      );
      continue;
    }

    const unordered = trimmed.match(/^[-*+]\s+(.*)$/);
    const ordered = trimmed.match(/^\d+[.)]\s+(.*)$/);
    if (unordered || ordered) {
      flushParagraph();
      const orderedFlag = Boolean(ordered);
      if (!list || list.ordered !== orderedFlag) {
        flushList();
        list = { ordered: orderedFlag, items: [] };
      }
      list.items.push((unordered || ordered)[1]);
      continue;
    }

    flushList();
    paragraph.push(trimmed);
  }

  flushAll();
  return html.join("");
}
