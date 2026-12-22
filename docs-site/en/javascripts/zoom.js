// Agrandit une capture dans une fenêtre native. Sans JavaScript, le lien ouvre simplement l'image.
document.addEventListener("click", (event) => {
  const link = event.target.closest(".dx-window a");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  event.stopPropagation();
  const source = link.querySelector("img");
  const dialog = document.createElement("dialog");
  dialog.className = "dx-zoom";
  dialog.setAttribute("aria-label", source.alt);
  const image = new Image();
  image.src = link.href;
  image.alt = source.alt;
  const close = document.createElement("button");
  close.type = "button";
  close.textContent = document.documentElement.lang === "fr" ? "Fermer" : "Close";
  dialog.append(close, image);
  dialog.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { dialog.remove(); link.focus(); });
  document.body.append(dialog);
  dialog.showModal();
}, true);
