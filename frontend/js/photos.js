/** Photos of real products. An organization registers one per manufacturer and part number, for all of its projects. */

import { api } from "./api.js";
import { html, on, openDialog, toast, webUrl } from "./dom.js";
import { tr } from "./i18n.js";
import { can, invalidate, refresh, resource } from "./workspace.js";

const MAX_SIDE = 1000; // pixels: enough for the report and small enough to send from a phone

/** The same rule as part_key() in backend/storage.py. */
const partKey = (part) => JSON.stringify([part.manufacturer, part.part_number].map((text) => text.trim().split(/\s+/).join(" ").toLowerCase()));

/** Only a real product has a photo, not a rating that still needs a manufacturer. */
const hasMaker = (part) => part.part_number !== "-" && part.manufacturer !== "-";

/** Returns a function that finds the photo of a part. */
export function photosOf(tenantId) {
  const photos = resource("photos", tenantId, () => api.partPhotos(tenantId)) || [];
  const byPart = new Map(photos.map((photo) => [partKey(photo), photo]));
  return (part) => byPart.get(partKey(part));
}

const pictures = new Map(); // photo id -> promise of an address. A changed photo has a new id.

function address(id) {
  if (!pictures.has(id)) {
    const url = api.partPhoto(id).then((blob) => URL.createObjectURL(blob));
    url.catch(() => pictures.delete(id));
    pictures.set(id, url);
  }
  return pictures.get(id);
}

const seriesText = (photo) => tr(`Series photo. It shows: ${photo.shows}`, `시리즈 대표 사진입니다. 사진 속 제품: ${photo.shows}`);
const describe = ({ manufacturer, part_number, spec }) => JSON.stringify({ manufacturer, part_number, spec });

/** Content of a table cell. Parts that still have to be selected have no part number, so they get no photo. */
export function photoCell(part, photo) {
  if (!hasMaker(part)) return "–";
  if (photo) {
    return html`<button type="button" class="photo-thumb" data-photo-part="${describe(part)}" title="${photo.shows && seriesText(photo)}"
      aria-label="${tr(`Photo of ${part.part_number}`, `${part.part_number} 사진 크게 보기`)}"><img data-photo="${photo.id}" alt="" /></button>
      ${photo.shows && html`<span class="photo-series">${tr("series", "시리즈")}</span>`}`;
  }
  if (!can("manage_catalog")) return "–";
  return html`<button type="button" class="photo-thumb photo-add" data-photo-part="${describe(part)}"
    aria-label="${tr(`Add a photo of ${part.part_number}`, `${part.part_number} 사진 넣기`)}">+</button>`;
}

/** Load the thumbnails below ``root`` and open the dialog on a click. */
export function bindPhotos(root, tenantId) {
  for (const img of root.querySelectorAll("img[data-photo]")) {
    address(img.dataset.photo).then((url) => (img.src = url), () => img.replaceWith("?"));
  }
  on(root, "click", "[data-photo-part]", (el) => {
    const part = JSON.parse(el.dataset.photoPart);
    openPhoto(tenantId, part, photosOf(tenantId)(part)).catch((err) => toast(err.message, { type: "error" }));
  });
}

function reload() {
  invalidate("photos");
  refresh();
}

/** Scales the picture down and writes it again as JPEG, which also removes the place and time a phone stores in it. */
async function shrink(file) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error(tr("This file is not a readable photo. Use JPG, PNG or WebP.", "사진으로 읽을 수 없는 파일입니다. JPG, PNG, WebP를 사용하세요."));
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff"; // JPEG has no transparency
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.86));
  if (!blob) throw new Error(tr("The photo could not be converted.", "사진을 변환하지 못했습니다."));
  return blob;
}

const imageIn = (data) => [...(data?.files || [])].find((file) => file.type.startsWith("image/"));

async function openPhoto(tenantId, part, photo) {
  const editable = can("manage_catalog");
  const current = photo ? await address(photo.id) : "";
  const search = `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(`${part.manufacturer} ${part.part_number}`)}`;
  let picked = null;
  let preview = "";

  const dialog = openDialog({
    title: part.part_number,
    subtitle: [part.manufacturer, part.spec].filter(Boolean).join(" · "),
    submit: editable && tr("Save", "저장"),
    cancel: tr("Close", "닫기"),
    body: html`
      <div class="photo-box">
        <img src="${current}" alt="${part.part_number}" ${!current && "hidden"} />
        <span ${current && "hidden"}>${tr("Drop a photo here or paste it with Ctrl+V", "사진을 여기에 끌어 놓거나 Ctrl+V로 붙여 넣으세요")}</span>
      </div>
      ${photo?.source_page && html`<p class="photo-origin">
        ${photo.shows && html`<strong>${seriesText(photo)}</strong> ${tr("Size and terminals of the ordered part can differ.", "주문하는 부품과 크기나 단자 배치가 다를 수 있습니다.")}<br />`}
        © ${part.manufacturer} · <a href="${webUrl(photo.source_page)}" target="_blank" rel="noopener noreferrer">${tr("Page of the manufacturer", "제조사 페이지")}</a></p>`}
      ${editable && html`
        <div class="actions">
          <label class="btn btn-secondary btn-sm file-button">${tr("Choose or take a photo", "사진 선택·촬영")}<input type="file" name="photo" accept="image/*" /></label>
          <a class="btn btn-secondary btn-sm" href="${search}" target="_blank" rel="noopener noreferrer">${tr("Search the web", "웹에서 찾기")}</a>
        </div>
        <p class="field-hint">${tr("Check that the photo shows exactly this part. All projects of the organization use it.", "이 품번의 사진이 맞는지 확인하세요. 조직의 모든 프로젝트에 표시됩니다.")}</p>`}`,
    onSubmit: async () => {
      if (!picked) throw new Error(tr("Choose a photo first.", "먼저 사진을 선택하세요."));
      await api.savePartPhoto(tenantId, part.manufacturer, part.part_number, picked);
      toast(tr("Photo saved.", "사진을 저장했습니다."), { type: "success" });
      reload();
    },
    onClose: () => preview && URL.revokeObjectURL(preview),
  });
  if (!editable) return;

  const { el, form } = dialog;
  const pick = (file) => dialog.busy(async () => {
    if (!file) throw new Error(tr("No picture found. Copy the picture itself, not its address.", "그림이 없습니다. 주소가 아니라 그림 자체를 복사하세요."));
    picked = await shrink(file);
    if (preview) URL.revokeObjectURL(preview);
    preview = URL.createObjectURL(picked);
    const img = form.querySelector(".photo-box img");
    img.src = preview;
    img.hidden = false;
    form.querySelector(".photo-box span").hidden = true;
    form.querySelector(".photo-origin")?.remove(); // it described the photo that is being replaced
  });
  form.elements.photo.addEventListener("change", (evt) => evt.target.files[0] && pick(evt.target.files[0]));
  el.addEventListener("paste", (evt) => {
    evt.preventDefault();
    pick(imageIn(evt.clipboardData));
  });
  el.addEventListener("dragover", (evt) => evt.preventDefault());
  el.addEventListener("drop", (evt) => {
    evt.preventDefault();
    pick(imageIn(evt.dataTransfer));
  });
  if (photo) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-danger-ghost";
    button.textContent = tr("Delete photo", "사진 삭제");
    button.addEventListener("click", () => dialog.busy(async () => {
      await api.deletePartPhoto(photo.id);
      dialog.close();
      toast(tr("Photo deleted.", "사진을 삭제했습니다."), { type: "success" });
      reload();
    }));
    el.querySelector(".modal-extra").append(button);
  }
}

/** Get the photos of the manufacturers for every part that has none. */
export function openMakerPhotos(tenantId, parts) {
  const find = photosOf(tenantId);
  const wanted = parts.filter((p) => hasMaker(p) && !find(p)).map(({ manufacturer, part_number }) => ({ manufacturer, part_number }));
  if (!wanted.length) {
    toast(tr("Every part has a photo already.", "모든 품목에 이미 사진이 있습니다."));
    return;
  }
  openDialog({
    title: tr("Photos of the manufacturers", "제조사 사진 채우기"),
    submit: tr("Get photos", "사진 받기"),
    cancel: tr("Cancel", "취소"),
    body: html`
      <p>${tr(`${wanted.length} parts have no photo. The server gets known pictures from the sites of the manufacturers. Your own photos stay.`,
        `사진이 없는 품목이 ${wanted.length}개입니다. 확인된 사진을 서버가 제조사 사이트에서 받습니다. 직접 넣은 사진은 그대로 둡니다.`)}</p>
      <p class="muted">${tr("The pictures belong to the manufacturers. Check their terms before you publish documents with them.",
        "사진의 권리는 각 제조사에 있습니다. 사진이 들어간 문서를 외부에 배포하기 전에 제조사의 이용 조건을 확인하세요.")}</p>`,
    onSubmit: async () => {
      const { saved, unknown, failed } = await api.makerPhotos(tenantId, wanted);
      if (saved.length) reload();
      const names = (list) => list.map((p) => `${p.manufacturer} ${p.part_number}`).join(", ");
      const series = saved.filter((p) => p.shows).length;
      const title = saved.length
        ? tr(`${saved.length} photos added, ${series} of them for the series`, `사진 ${saved.length}장을 넣었습니다 (시리즈 대표 ${series}장)`)
        : tr("No photo was added", "추가된 사진이 없습니다");
      if (!unknown.length && !failed.length) {
        toast(title, { type: "success" });
        return;
      }
      openDialog({
        title,
        submit: tr("OK", "확인"),
        body: html`
          ${failed.length > 0 && html`<p><strong>${tr("Not received, try again later:", "받지 못했습니다. 나중에 다시 시도하세요:")}</strong> ${names(failed)}</p>`}
          ${unknown.length > 0 && html`<p><strong>${tr("No checked photo is known, add your own:", "확인된 제조사 사진이 없습니다. 직접 넣으세요:")}</strong> ${names(unknown)}</p>`}`,
      });
    },
  });
}

/** Letters and digits only, because a file name cannot contain every character of a part number. */
const plain = (text) => text.normalize("NFC").toUpperCase().replace(/[^\p{L}\p{N}]/gu, "");

/** Several photos at once. The file name says which part it is. */
export function openPhotoImport(tenantId, parts) {
  const byName = new Map();
  for (const part of parts) {
    if (!hasMaker(part)) continue;
    const name = plain(part.part_number);
    byName.set(name, (byName.get(name) || new Map()).set(part.manufacturer, part));
  }
  const example = parts.find(hasMaker)?.part_number || "ABS53c/30";
  openDialog({
    title: tr("Add several photos", "사진 여러 장 넣기"),
    submit: tr("Add", "넣기"),
    cancel: tr("Cancel", "취소"),
    body: html`
      <p>${tr(`Name each file like the part number, for example "${plain(example)}.jpg". Spaces and signs can be left out. An existing photo is replaced.`,
        `파일 이름을 품번과 같게 하세요. 예: "${plain(example)}.jpg". 공백과 기호는 빼도 됩니다. 이미 있는 사진은 새 사진으로 바뀝니다.`)}</p>
      <input class="input" type="file" name="photos" accept="image/*" multiple required aria-label="${tr("Photos", "사진")}" />`,
    onSubmit: async ({ form }) => {
      const problems = [];
      let count = 0;
      for (const file of form.elements.photos.files) {
        const makers = byName.get(plain(file.name.replace(/\.[^.]+$/, "")));
        try {
          if (!makers) throw new Error(tr("no part of this list has this number", "이 목록에 없는 품번입니다"));
          if (makers.size > 1) throw new Error(tr("several manufacturers use this number, add it to the part itself", "제조사가 둘 이상인 품번입니다. 품목에서 직접 넣으세요"));
          const [part] = makers.values();
          await api.savePartPhoto(tenantId, part.manufacturer, part.part_number, await shrink(file));
          count += 1;
        } catch (err) {
          problems.push(`${file.name}: ${err.message}`);
        }
      }
      if (count) reload();
      const title = tr(`${count} photos added`, `사진 ${count}장을 넣었습니다`);
      if (!problems.length) toast(title, { type: "success" });
      else {
        openDialog({ title, subtitle: tr("These files were not used.", "넣지 못한 파일입니다."), submit: tr("OK", "확인"), body: html`<ul class="notes">${problems.map((p) => html`<li>${p}</li>`)}</ul>` });
      }
    },
  });
}
