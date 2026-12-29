#!/usr/bin/env node
/**
 * Make every app icon from assets/icons/icon.svg and icon-small.svg (up to 48 pixels).
 * Run it after a change of the drawings and commit the results. Needs Playwright with Chromium.
 *
 * Usage: node scripts/build_icons.js
 */

const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..");
const ASSETS = path.join(ROOT, "assets", "icons");
const WEB = path.join(ROOT, "frontend", "icons");
const MOBILE = path.join(ROOT, "mobile", "resources");

const ICON = fs.readFileSync(path.join(ASSETS, "icon.svg"), "utf8");
const SMALL = fs.readFileSync(path.join(ASSETS, "icon-small.svg"), "utf8");

const inside = (svg) => svg.replace(/^[\s\S]*?<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "");
const [, defs] = /(<defs>[\s\S]*?<\/defs>)/.exec(ICON);
const drawing = inside(ICON).replace(defs, "").replace(/<rect[^>]*rx="228"[^>]*>/g, "");
const square = '<rect width="1024" height="1024" fill="url(#bg)"/><rect width="1024" height="1024" fill="url(#glow)"/>';

const svg = (content, size = 1024) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">${content}</svg>\n`;
const scaled = (content, factor, size = 1024) => {
  const offset = (size - 1024 * factor) / 2;
  return `<g transform="translate(${offset} ${offset}) scale(${factor})">${content}</g>`;
};
const splash = (color) => svg(`<rect width="2732" height="2732" fill="${color}"/>${scaled(inside(ICON), 0.5, 2732)}`, 2732);

/** An .ico file is a table of contents followed by PNG images. */
function ico(images) {
  const header = Buffer.alloc(6 + 16 * images.length);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(images.length, 4);
  let offset = header.length;
  images.forEach(({ size, png }, i) => {
    const entry = 6 + 16 * i;
    header.writeUInt8(size % 256, entry); // 0 means 256
    header.writeUInt8(size % 256, entry + 1);
    header.writeUInt16LE(1, entry + 4);
    header.writeUInt16LE(32, entry + 6);
    header.writeUInt32LE(png.length, entry + 8);
    header.writeUInt32LE(offset, entry + 12);
    offset += png.length;
  });
  return Buffer.concat([header, ...images.map(({ png }) => png)]);
}

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  async function png(source, size) {
    await page.setViewportSize({ width: size, height: size });
    await page.setContent(`<style>body { margin: 0 } svg { display: block; width: ${size}px; height: ${size}px }</style>${source}`);
    return page.screenshot({ omitBackground: true });
  }

  const images = {};
  for (const size of [16, 32, 48, 64, 128, 192, 256, 512, 1024]) {
    images[size] = await png(size <= 48 ? SMALL : ICON, size);
    fs.writeFileSync(path.join(ASSETS, `icon-${size}.png`), images[size]);
  }
  // macOS icons have an empty margin.
  fs.writeFileSync(path.join(ASSETS, "icon-mac.png"), await png(svg(scaled(inside(ICON), 0.805)), 1024));
  const windows = ico([16, 32, 48, 64, 128, 256].map((size) => ({ size, png: images[size] })));
  fs.writeFileSync(path.join(ASSETS, "icon.ico"), windows);

  for (const size of [192, 512]) fs.writeFileSync(path.join(WEB, `icon-${size}.png`), images[size]);
  // Launchers cut these to their own shape.
  fs.writeFileSync(path.join(WEB, "icon-maskable.png"), await png(svg(defs + square + scaled(drawing, 0.78)), 512));
  fs.writeFileSync(path.join(WEB, "favicon.ico"), ico([16, 32, 48].map((size) => ({ size, png: images[size] }))));
  fs.writeFileSync(path.join(WEB, "icon.svg"), ICON);
  fs.writeFileSync(path.join(ROOT, "desktop", "icon.svg"), ICON); // start screen
  await browser.close();

  fs.writeFileSync(path.join(MOBILE, "icon-only.svg"), ICON);
  fs.writeFileSync(path.join(MOBILE, "icon-foreground.svg"), svg(defs + scaled(drawing, 0.85)));
  fs.writeFileSync(path.join(MOBILE, "icon-background.svg"), svg(defs + square));
  fs.writeFileSync(path.join(MOBILE, "splash.svg"), splash("#eff2f6"));
  fs.writeFileSync(path.join(MOBILE, "splash-dark.svg"), splash("#11141c"));
})();
