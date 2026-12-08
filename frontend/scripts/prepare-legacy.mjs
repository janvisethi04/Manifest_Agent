import { mkdir, readFile, writeFile } from "node:fs/promises";

const source = await readFile(new URL("../../static/index.html", import.meta.url), "utf8");
const style = source.match(/<style>([\s\S]*?)<\/style>/i);
const body = source.match(/<body>([\s\S]*?)<\/body>/i);
const script = body?.[1].match(/<script>([\s\S]*?)<\/script>\s*$/i);

if (!style || !body || !script || (body[1].match(/<script\b/gi) || []).length !== 1) {
  throw new Error("The frozen HTML entry must contain one stylesheet and one final runtime script.");
}

const originalMarkup = body[1].slice(0, script.index);
const emailForm = /<form id="emailForm">[\s\S]*?<\/form>/;
const answerField = /<div class="typed-note">\s*<label for="typedReply">[\s\S]*?<\/textarea>\s*<\/div>/;
if (!emailForm.test(originalMarkup) || !answerField.test(originalMarkup)) {
  throw new Error("The legacy journey email form or answer field is missing.");
}
const markup = originalMarkup
  .replace(emailForm, '<div id="reactPrimingEmailSlot" style="display: contents"></div>')
  .replace(answerField, '<div id="reactPrimingAnswerSlot" style="display: contents"></div>')
  .replace('<div id="emptyState"', '<div id="reactVoiceTranscriptSlot" style="display: contents"></div><div id="emptyState"');
await Promise.all([
  mkdir(new URL("../generated/", import.meta.url), { recursive: true }),
  mkdir(new URL("../public/", import.meta.url), { recursive: true }),
]);
await Promise.all([
  writeFile(new URL("../generated/journey.ts", import.meta.url), `export const journeyMarkup = ${JSON.stringify(markup)};\n`),
  writeFile(new URL("../generated/journey.css", import.meta.url), style[1]),
  writeFile(new URL("../public/journey-runtime.js", import.meta.url), script[1]),
]);
