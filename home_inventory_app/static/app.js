const $ = (s) => document.querySelector(s);

const video = $("#video");
const canvas = $("#canvas");
const preview = $("#preview");
const startCam = $("#startCam");
const snap = $("#snap");
const retake = $("#retake");
const fileInput = $("#fileInput");
const scanBtn = $("#scanBtn");
const scanStatus = $("#scanStatus");
const scanResult = $("#scanResult");
const roomInput = $("#roomInput");
const searchInput = $("#searchInput");
const roomFilter = $("#roomFilter");
const itemGrid = $("#itemGrid");
const modal = $("#modal");
const modalBody = $("#modalBody");

let stream = null;
let pendingBlob = null;

document.querySelectorAll("nav button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("nav button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    btn.classList.add("active");
    $("#" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "inventory") loadInventory();
  });
});

startCam.addEventListener("click", async () => {
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" } },
      audio: false,
    });
    video.srcObject = stream;
    snap.disabled = false;
    startCam.disabled = true;
    setStatus("Camera ready. Frame an item and tap Take photo.");
  } catch (err) {
    setStatus("Camera unavailable: " + err.message + ". You can use Upload file instead.", "error");
  }
});

snap.addEventListener("click", () => {
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0);
  canvas.toBlob((blob) => {
    pendingBlob = blob;
    showPreview(URL.createObjectURL(blob));
  }, "image/jpeg", 0.92);
});

fileInput.addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  pendingBlob = file;
  showPreview(URL.createObjectURL(file));
});

retake.addEventListener("click", () => {
  pendingBlob = null;
  preview.hidden = true;
  preview.src = "";
  video.hidden = false;
  retake.hidden = true;
  scanBtn.disabled = true;
  scanResult.innerHTML = "";
  setStatus("");
});

function showPreview(src) {
  preview.src = src;
  preview.hidden = false;
  video.hidden = true;
  retake.hidden = false;
  scanBtn.disabled = false;
  scanResult.innerHTML = "";
  setStatus("Ready to identify.");
}

scanBtn.addEventListener("click", async () => {
  if (!pendingBlob) return;
  scanBtn.disabled = true;
  setStatus("Identifying items... this may take 10-20s.");

  const fd = new FormData();
  fd.append("photo", pendingBlob, "scan.jpg");
  if (roomInput.value.trim()) fd.append("room", roomInput.value.trim());

  try {
    const res = await fetch("/api/scan", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) {
      setStatus(data.error || data.detail || "Scan failed", "error");
      scanBtn.disabled = false;
      return;
    }
    if (data.error) {
      setStatus(data.error, "error");
    } else {
      setStatus(`Added ${data.items.length} item(s) to your inventory.`, "ok");
    }
    renderScanResult(data);
  } catch (err) {
    setStatus("Network error: " + err.message, "error");
  } finally {
    scanBtn.disabled = false;
  }
});

function renderScanResult(data) {
  const items = data.items || [];
  scanResult.innerHTML = "";
  if (data.scene_summary) {
    const p = document.createElement("p");
    p.className = "status";
    p.textContent = data.scene_summary;
    scanResult.appendChild(p);
  }
  const grid = document.createElement("div");
  grid.className = "grid scan-result";
  items.forEach((it) => grid.appendChild(itemCard(it)));
  scanResult.appendChild(grid);
}

function itemCard(it) {
  const card = document.createElement("div");
  card.className = "card";
  card.addEventListener("click", () => openModal(it));
  card.innerHTML = `
    ${it.photo_url ? `<img src="${it.photo_url}" alt="">` : ""}
    <div class="card-body">
      <h3>${escapeHtml(it.name)}</h3>
      <div class="meta">${escapeHtml(it.category)}${it.room ? " · " + escapeHtml(it.room) : ""}</div>
    </div>`;
  return card;
}

function openModal(it) {
  modalBody.innerHTML = `
    ${it.photo_url ? `<img src="${it.photo_url}" alt="">` : ""}
    <h2>${escapeHtml(it.name)}</h2>
    <div class="field"><strong>Category</strong>${escapeHtml(it.category || "")}</div>
    ${it.room ? `<div class="field"><strong>Room</strong>${escapeHtml(it.room)}</div>` : ""}
    <div class="field"><strong>Description</strong>${escapeHtml(it.description || "")}</div>
    ${it.estimated_value_usd != null ? `<div class="field"><strong>Est. value</strong>$${it.estimated_value_usd}</div>` : ""}
    <div class="field"><strong>Added</strong>${new Date(it.timestamp).toLocaleString()}</div>
    <button class="delete-btn" id="deleteBtn">Delete</button>
  `;
  modal.hidden = false;
  $("#deleteBtn").addEventListener("click", async () => {
    if (!confirm("Delete this item?")) return;
    await fetch(`/api/items/${it.id}`, { method: "DELETE" });
    modal.hidden = true;
    loadInventory();
  });
}

$("#modalClose").addEventListener("click", () => { modal.hidden = true; });
modal.addEventListener("click", (e) => { if (e.target === modal) modal.hidden = true; });

$("#refreshBtn").addEventListener("click", loadInventory);
searchInput.addEventListener("input", debounce(loadInventory, 300));
roomFilter.addEventListener("change", loadInventory);

async function loadInventory() {
  const params = new URLSearchParams();
  if (searchInput.value.trim()) params.set("q", searchInput.value.trim());
  if (roomFilter.value) params.set("room", roomFilter.value);
  const res = await fetch("/api/items?" + params);
  const items = await res.json();

  itemGrid.innerHTML = "";
  if (!items.length) {
    itemGrid.innerHTML = '<p class="status">No items yet. Scan something!</p>';
  } else {
    items.forEach((it) => itemGrid.appendChild(itemCard(it)));
  }
  await loadRooms();
}

async function loadRooms() {
  const res = await fetch("/api/rooms");
  const rooms = await res.json();
  const current = roomFilter.value;
  roomFilter.innerHTML = '<option value="">All rooms</option>' +
    rooms.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join("");
  roomFilter.value = current;
  $("#roomList").innerHTML = rooms.map((r) => `<option value="${escapeHtml(r)}">`).join("");
}

function setStatus(msg, kind = "") {
  scanStatus.textContent = msg;
  scanStatus.className = "status " + kind;
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

loadRooms();
