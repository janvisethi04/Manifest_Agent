import { flushSync } from "react-dom";

function copyPage(sheet: HTMLElement) {
  const page = sheet.cloneNode(true) as HTMLElement;
  page.removeAttribute("id");
  page.removeAttribute("data-turning");
  page.classList.add("journal-page-copy");
  page.querySelectorAll("[id], [for]").forEach(element => {
    element.removeAttribute("id");
    element.removeAttribute("for");
  });
  const fields = sheet.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea");
  page.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea")
    .forEach((field, index) => { field.value = fields[index].value; });
  page.inert = true;
  page.setAttribute("aria-hidden", "true");
  return page;
}

function makeLeaf(page: HTMLElement, height: number) {
  const leaf = document.createElement("div");
  const bends = [0, 7, 9, 10];
  leaf.className = "journal-turning-leaf";
  leaf.inert = true;
  leaf.setAttribute("aria-hidden", "true");
  leaf.style.setProperty("--page-height", `${height}px`);
  leaf.style.setProperty("--segments", String(bends.length));
  let parent = leaf;
  bends.forEach((bend, index) => {
    const segment = document.createElement("div");
    segment.className = "journal-leaf-segment";
    segment.style.setProperty("--segment", String(index));
    segment.style.setProperty("--bend", `${bend}deg`);
    for (const back of [false, true]) {
      const face = document.createElement("div");
      face.className = back ? "journal-leaf-face journal-leaf-back" : "journal-leaf-face";
      const art = document.createElement("div");
      art.className = "journal-leaf-art";
      if (!back) art.append(page.cloneNode(true));
      face.append(art);
      segment.append(face);
    }
    parent.append(segment);
    parent = segment;
  });
  return leaf;
}

export async function flipPage(sheet: HTMLElement, overlays: HTMLElement,
                               render: () => void, backwards: boolean, signal: AbortSignal) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !sheet.animate) {
    render();
    return;
  }
  const duration = 780;
  const previousHeight = sheet.offsetHeight;
  const previousPage = copyPage(sheet);
  const stack = sheet.parentElement!;
  let leaf: HTMLElement | undefined;
  let covered: HTMLElement | undefined;
  sheet.inert = true;
  sheet.setAttribute("data-turning", "");
  try {
    flushSync(render);
    const nextHeight = sheet.offsetHeight;
    stack.style.minHeight = `${Math.max(previousHeight, nextHeight)}px`;
    stack.style.setProperty("--turn-time", `${duration}ms`);
    stack.dataset.direction = backwards ? "back" : "forward";
    if (backwards) {
      covered = document.createElement("div");
      covered.className = "journal-covered-page";
      covered.style.setProperty("--page-height", `${previousHeight}px`);
      covered.append(previousPage);
      overlays.append(covered);
    }
    leaf = makeLeaf(backwards ? copyPage(sheet) : previousPage, backwards ? nextHeight : previousHeight);
    overlays.append(leaf);
    const animation = leaf.animate([
      { offset: 0, transform: "translateZ(0.5px) rotateX(0deg)" },
      { offset: .48, transform: "translateZ(0.5px) rotateX(89deg)" },
      { offset: 1, transform: "translateZ(0.5px) rotateX(180deg)" },
    ], { duration, easing: "cubic-bezier(.36,.02,.35,1)", direction: backwards ? "reverse" : "normal", fill: "both" });
    const cancel = () => animation.cancel();
    signal.addEventListener("abort", cancel, { once: true });
    if (signal.aborted) cancel();
    try { await animation.finished.catch(() => {}); }
    finally { signal.removeEventListener("abort", cancel); }
  } finally {
    leaf?.remove();
    covered?.remove();
    delete stack.dataset.direction;
    stack.style.removeProperty("min-height");
    stack.style.removeProperty("--turn-time");
    sheet.removeAttribute("data-turning");
    sheet.inert = false;
  }
}
