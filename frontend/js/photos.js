/** Photos of real products: shown in the parts list, registered once per part number for the whole organization. */

import { api } from "./api.js";
import { askForm } from "./dialog.js";
import { html } from "./html.js";
import { t, tr } from "./i18n.js";

const MAX_SIDE = 1000; // pixels; enough for the report and small enough to send from a phone
const loaded = new Map(); // photo id -> promise of an object URL. A changed photo gets a new id.

function photoUrl(id) {
  if (!loaded.has(id)) {
    const url = api.getPartPhoto(id).then((blob) => URL.createObjectURL(blob));
    url.catch(() => loaded.delete(id));
    loaded.set(id, url);
  }
  return loaded.get(id);
}

const seriesText = (part) => tr(`Series photo. Product shown: ${part.photo_shows}`, `시리즈 대표 사진 · 사진 속 제품: ${part.photo_shows}`);

/** Table cell for a part { photo_id, photo_shows, manufacturer, part_number, spec }; index points into the list given to bindPhotos. */
export function photoCell(part, index, canEdit) {
  if (part.photo_id) {
    return html`<td class="photo-cell"><button type="button" class="photo-thumb" data-photo-part="${index}" aria-label="${tr(`Photo of ${part.part_number}`, `${part.part_number} 사진 크게 보기`)}"><img data-photo="${part.photo_id}" alt="" /></button>${part.photo_shows ? html`<div class="sub-text" title="${seriesText(part)}">${tr("series", "시리즈")}</div>` : ""}</td>`;
  }
  return html`<td class="photo-cell">${canEdit ? html`<button type="button" class="photo-thumb empty" data-photo-part="${index}" aria-label="${tr(`Add photo of ${part.part_number}`, `${part.part_number} 사진 넣기`)}">${tr("+ Photo", "+ 사진")}</button>` : html`<span class="text-muted">-</span>`}</td>`;
}

/** Load the thumbnails and open the photo dialog on click. ctx: { tenantId, canEdit, onReload, showToast } */
export function bindPhotos(container, parts, ctx) {
  container.querySelectorAll("img[data-photo]").forEach(async (img) => {
    try {
      img.src = await photoUrl(img.dataset.photo);
    } catch {
      img.replaceWith(tr("Not loaded", "불러오지 못함"));
    }
  });
  container.querySelectorAll("[data-photo-part]").forEach((btn) => {
    btn.addEventListener("click", () => openPhoto(parts[Number(btn.dataset.photoPart)], ctx).catch((err) => ctx.showToast(err.message)));
  });
}

/** Scaled down and saved again as JPEG. This also removes the place and time a phone writes into its photos. */
async function shrink(file) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error(tr("This file cannot be read as a photo. Use JPG, PNG or WebP.", "사진으로 읽을 수 없는 파일입니다. JPG, PNG, WebP를 쓰세요."));
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error(tr("The photo could not be converted.", "사진을 변환하지 못했습니다.")))), "image/jpeg", 0.86);
  });
}

const searchUrl = (part) => `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(`${part.manufacturer} ${part.part_number}`)}`;

async function openPhoto(part, { tenantId, canEdit, onReload, showToast }) {
  const current = part.photo_id ? await photoUrl(part.photo_id) : "";
  const box = document.createElement("dialog");
  box.className = "ask-dialog photo-dialog";
  box.innerHTML = html`
    <form>
      <h2>${part.part_number}</h2>
      <p>${part.manufacturer} · ${part.spec}</p>
      <div class="photo-box" data-drop>
        <img src="${current}" alt="${part.part_number}" ${current ? "" : "hidden"} />
        <span ${current ? "hidden" : ""}>${tr("Drop a photo here or paste it with Ctrl+V", "사진을 여기에 끌어 놓거나 Ctrl+V로 붙여넣으세요")}</span>
      </div>
      ${
        part.photo_page
          ? html`
          <p class="photo-origin">
            ${part.photo_shows ? html`<b>${seriesText(part)}</b><br />${tr("Size and terminals of the ordered type can differ.", "주문 형번과 크기·단자 배치가 다를 수 있습니다.")}<br />` : ""}
            <a href="${part.photo_page}" target="_blank" rel="noopener noreferrer">${tr("Manufacturer's page ↗", "제조사 페이지 ↗")}</a> © ${part.manufacturer}
          </p>`
          : ""
      }
      ${
        canEdit
          ? html`
          <div class="btn-row">
            <label class="btn btn-secondary btn-sm">${tr("Choose or take a photo", "사진 선택 · 촬영")}<input type="file" accept="image/*" class="visually-hidden" /></label>
            <a class="btn btn-secondary btn-sm" href="${searchUrl(part)}" target="_blank" rel="noopener noreferrer">${tr("Search the web ↗", "웹에서 찾기 ↗")}</a>
          </div>
          <p class="ask-hint">${tr("Check that the photo shows exactly this part number. Every project of the organization uses it.", "이 형번의 사진이 맞는지 확인하고 저장하세요. 같은 형번을 쓰는 조직의 모든 프로젝트에 표시됩니다.")}</p>`
          : ""
      }
      <p class="ask-error" role="alert" hidden></p>
      <div class="ask-actions">
        ${canEdit && current ? html`<button type="button" class="btn btn-danger-ghost" data-remove>${tr("Delete photo", "사진 삭제")}</button>` : ""}
        <button type="button" class="btn btn-secondary" data-close>${tr("Close", "닫기")}</button>
        ${canEdit ? html`<button type="submit" class="btn btn-primary" disabled>${t("btnSave")}</button>` : ""}
      </div>
    </form>`;
  document.body.append(box);

  const img = box.querySelector(".photo-box img");
  const error = box.querySelector(".ask-error");
  const save = box.querySelector("[type=submit]");
  let picked = null;
  let preview = "";

  const attempt = async (action) => {
    error.hidden = true;
    try {
      await action();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    }
  };
  const pick = (file) =>
    attempt(async () => {
      if (!file) throw new Error(tr("No picture found. Copy the picture itself, not its address.", "그림이 없습니다. 주소가 아니라 그림 자체를 복사하세요 (이미지 복사)."));
      picked = await shrink(file);
      if (preview) URL.revokeObjectURL(preview);
      preview = URL.createObjectURL(picked);
      img.src = preview;
      img.hidden = false;
      box.querySelector(".photo-box span").hidden = true;
      box.querySelector(".photo-origin")?.remove(); // it described the photo that is being replaced
      save.disabled = false;
    });
  const finish = async (message) => {
    box.close();
    await onReload();
    showToast(message);
  };
  const imageIn = (data) => [...(data?.files || [])].find((f) => f.type.startsWith("image/"));

  box.addEventListener("close", () => {
    if (preview) URL.revokeObjectURL(preview);
    box.remove();
  });
  box.querySelector("[data-close]").addEventListener("click", () => box.close());
  box.querySelector("form").addEventListener("submit", (event) => event.preventDefault());
  if (canEdit) {
    box.querySelector("[type=file]").addEventListener("change", (event) => event.target.files[0] && pick(event.target.files[0]));
    box.addEventListener("paste", (event) => {
      event.preventDefault();
      pick(imageIn(event.clipboardData));
    });
    box.addEventListener("dragover", (event) => event.preventDefault());
    box.addEventListener("drop", (event) => {
      event.preventDefault();
      pick(imageIn(event.dataTransfer));
    });
    box.querySelector("form").addEventListener("submit", () =>
      attempt(async () => {
        save.disabled = true;
        try {
          await api.savePartPhoto(tenantId, part.manufacturer, part.part_number, picked);
        } catch (err) {
          save.disabled = false;
          throw err;
        }
        await finish(tr("Photo saved.", "사진을 저장했습니다."));
      })
    );
    box.querySelector("[data-remove]")?.addEventListener("click", () =>
      attempt(async () => {
        await api.deletePartPhoto(part.photo_id);
        await finish(tr("Photo deleted.", "사진을 삭제했습니다."));
      })
    );
  }
  box.showModal();
}

/** Photos from the manufacturers' sites for every part that has none. */
export async function fetchMakerPhotos(parts, { tenantId, onReload, showToast, showNotice }, button) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = tr("Fetching photos…", "사진 받는 중…");
  try {
    const wanted = parts.filter((p) => !p.photo_id).map(({ manufacturer, part_number }) => ({ manufacturer, part_number }));
    const { saved, unknown, failed } = await api.fetchMakerPhotos(tenantId, wanted);
    const series = saved.filter((p) => p.shows).length;
    if (saved.length) await onReload();
    showToast(
      saved.length
        ? tr(`${saved.length} photos added, ${series} of them series photos.`, `사진 ${saved.length}장을 넣었습니다. 그중 ${series}장은 시리즈 대표 사진입니다.`)
        : tr("No photo was added.", "넣은 사진이 없습니다.")
    );
    const names = (list) => list.map((p) => `${p.manufacturer} ${p.part_number}`).join(", ");
    showNotice(
      tr("Parts still without a photo", "아직 사진이 없는 품목"),
      [
        failed.length && tr(`Not received now, try again later: ${names(failed)}`, `지금 받지 못함, 나중에 다시 누르세요: ${names(failed)}`),
        unknown.length && tr(`No checked photo on a manufacturer's site, add your own: ${names(unknown)}`, `확인된 제조사 사진 없음, 직접 넣으세요: ${names(unknown)}`),
      ].filter(Boolean)
    );
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

/** Letters and digits only: file names cannot contain every character of a part number. */
const plain = (text) => text.normalize("NFC").toUpperCase().replace(/[^\p{L}\p{N}]/gu, "");

/** Several photos at once. The file name says which part it is. */
export async function importPhotos(parts, { tenantId, onReload, showToast, showNotice }) {
  const byName = new Map();
  for (const part of parts) {
    const name = plain(part.part_number);
    const makers = byName.get(name) || new Map();
    byName.set(name, makers.set(part.manufacturer, part));
  }
  const problems = [];
  const result = await askForm({
    title: tr("Add several photos", "사진 여러 장 넣기"),
    message: tr(`Name each file like the part number, for example "${parts[0].part_number}.jpg". Spaces and signs such as / may be left out. A part that already has a photo gets the new one.`, `파일 이름을 형번과 같게 하세요. 예: "${parts[0].part_number}.jpg" 공백과 기호(/ 등)는 빼도 됩니다. 이미 사진이 있는 형번은 새 사진으로 바뀝니다.`),
    fields: [{ name: "photos", label: tr("Photos (JPG, PNG, WebP)", "사진 (JPG, PNG, WebP)"), type: "file", accept: "image/*", multiple: true, required: true }],
    submitLabel: tr("Add", "넣기"),
    onSubmit: async (_, form) => {
      let count = 0;
      problems.length = 0;
      for (const file of form.elements.photos.files) {
        const makers = byName.get(plain(file.name.replace(/\.[^.]+$/, "")));
        try {
          if (!makers) throw new Error(tr("no such part number in this list", "이 목록에 없는 형번입니다"));
          if (makers.size > 1) throw new Error(tr("several makers use this part number, add it by hand", "제조사가 둘 이상인 형번입니다. 품목에서 직접 넣으세요"));
          const [part] = makers.values();
          await api.savePartPhoto(tenantId, part.manufacturer, part.part_number, await shrink(file));
          count += 1;
        } catch (err) {
          problems.push(`${file.name}: ${err.message}`);
        }
      }
      return { count };
    },
  });
  if (!result) return;
  await onReload();
  showToast(tr(`${result.count} photos added.`, `사진 ${result.count}장을 넣었습니다.`));
  showNotice(tr("Photos that were not added", "넣지 못한 사진"), problems);
}
