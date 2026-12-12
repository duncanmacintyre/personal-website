// Select-all-and-copy on the CV gives a clean plain-text resume.
//
// Browsers' own plain text for this layout drops the bullets and numbers
// (they're drawn by CSS), splits "Select courses:" from its list, includes
// the site links, and puts blank lines in odd places. When the whole CV is
// selected, this writes the text from the page instead, in reading order.
// Partial selections are left to the browser.

function cvText(main) {
  const lines = [];
  const blank = () => {
    if (lines.length && lines[lines.length - 1] !== "") lines.push("");
  };
  const clean = (el) => el.innerText.replace(/\s+/g, " ").trim();

  function list(el) {
    const prefix = (n) =>
      el.classList.contains("bullets") ? "• " :
      el.classList.contains("numbered") ? n + ". " : "";
    [...el.children].forEach((li, i) => {
      const paras = li.querySelectorAll(":scope > p");
      if (!paras.length) { lines.push(prefix(i + 1) + clean(li)); return; }
      const first = li.cloneNode(true);
      first.querySelectorAll(":scope > p").forEach((p) => p.remove());
      lines.push(prefix(i + 1) + first.textContent.replace(/\s+/g, " ").trim());
      paras.forEach((p) => lines.push("   " + clean(p)));
    });
  }

  function walk(el) {
    for (const c of el.children) {
      if (c.getAttribute("aria-hidden") === "true") continue;
      const tag = c.tagName;
      if (tag === "SECTION" || tag === "ASIDE" || tag === "HEADER" ||
          c.classList.contains("entry")) {
        blank();
        walk(c);
      } else if (tag === "DIV") {
        walk(c);
      } else if (tag === "UL" || tag === "OL") {
        list(c);
      } else if (tag === "H2") {
        lines.push(clean(c));
        blank();
      } else if (c.classList.contains("loc")) {
        // The header's line break is part of the layout, so keep it.
        c.innerText.split("\n").forEach((s) => lines.push(s.replace(/\s+/g, " ").trim()));
      } else {
        if (c.classList.contains("label") || c.closest(".pubs") && tag === "P") blank();
        lines.push(clean(c));
      }
    }
  }

  walk(main);
  return lines.join("\n").trim() + "\n";
}

document.addEventListener("copy", (e) => {
  const main = document.querySelector("main.cv");
  const sel = document.getSelection();
  if (!main || !sel || !sel.rangeCount) return;
  const r = sel.getRangeAt(0);
  const m = document.createRange();
  m.selectNodeContents(main);
  if (r.compareBoundaryPoints(Range.START_TO_START, m) > 0 ||
      r.compareBoundaryPoints(Range.END_TO_END, m) < 0) return;
  e.clipboardData.setData("text/plain", cvText(main));
  e.preventDefault();
});
