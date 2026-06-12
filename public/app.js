const form = document.getElementById("convertForm");
const input = document.getElementById("fileInput");
const dropZone = document.getElementById("dropZone");
const dropTitle = document.getElementById("dropTitle");
const fileMeta = document.getElementById("fileMeta");
const inputFormat = document.getElementById("inputFormat");
const outputFormat = document.getElementById("outputFormat");
const button = document.getElementById("convertButton");
const statusBox = document.getElementById("status");
const result = document.getElementById("result");
const outputName = document.getElementById("outputName");
const downloadLink = document.getElementById("downloadLink");
const preview = document.getElementById("preview");
const resultMeta = document.getElementById("resultMeta");

input.addEventListener("change", () => setFile(input.files[0]));

["dragenter", "dragover"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
  });
});

dropZone.addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (!file) return;
  const transfer = new DataTransfer();
  transfer.items.add(file);
  input.files = transfer.files;
  setFile(file);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!input.files.length) return;

  const data = new FormData();
  data.append("file", input.files[0]);
  data.append("inputFormat", inputFormat.value);
  data.append("outputFormat", outputFormat.value);

  setBusy(true);
  result.classList.add("hidden");
  setStatus("Converting and preparing your download...", false);

  try {
    const response = await fetch("/convert", { method: "POST", body: data });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Conversion failed.");

    outputName.textContent = payload.outputName;
    downloadLink.href = payload.downloadData
      ? makeDownloadUrl(payload.downloadData, payload.contentType)
      : payload.downloadUrl;
    downloadLink.setAttribute("download", payload.outputName);
    preview.textContent = payload.preview;
    resultMeta.textContent = `${labelFormat(payload.inputFormat)} → ${labelFormat(payload.outputFormat)} • ${formatBytes(payload.size)}`;
    result.classList.remove("hidden");
    setStatus("Done. Your converted file is ready.", false);
    result.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
});

function setFile(file) {
  if (!file) return;
  if (file.size > 3 * 1024 * 1024) {
    input.value = "";
    button.disabled = true;
    setStatus("That file is larger than the 3 MB deployment limit.", true);
    return;
  }
  dropTitle.textContent = file.name;
  fileMeta.textContent = `${formatBytes(file.size)} • Ready to convert`;
  dropZone.classList.add("has-file");
  button.disabled = false;
  setStatus("File selected. Choose the formats and convert.", false);
}

function setBusy(isBusy) {
  button.disabled = isBusy;
  button.classList.toggle("busy", isBusy);
  button.querySelector("span").textContent = isBusy ? "Converting..." : "Convert file";
}

function setStatus(message, isError) {
  statusBox.textContent = message;
  statusBox.classList.toggle("error", isError);
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / Math.pow(1024, index)).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function labelFormat(value) {
  return value === "pickle" ? "Pickle" : value.charAt(0).toUpperCase() + value.slice(1);
}

function makeDownloadUrl(encoded, contentType) {
  const binary = atob(encoded);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return URL.createObjectURL(new Blob([bytes], { type: contentType || "application/octet-stream" }));
}
