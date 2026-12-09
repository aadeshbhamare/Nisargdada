const menuButton = document.querySelector(".menu-toggle");
const navigation = document.querySelector("#primary-nav");
const equipmentTrigger = document.querySelector(".nav-trigger");
const megaMenu = document.querySelector("#equipment-mega-menu");
const openMenuLabel = menuButton?.getAttribute("aria-label") || "Open navigation";

if (menuButton && navigation) {
  menuButton.addEventListener("click", () => {
    const expanded = menuButton.getAttribute("aria-expanded") === "true";
    menuButton.setAttribute("aria-expanded", String(!expanded));
    menuButton.setAttribute("aria-label", expanded ? openMenuLabel : "Close navigation");
    navigation.classList.toggle("is-open", !expanded);
    if (expanded) closeMegaMenu();
  });

  navigation.addEventListener("click", (event) => {
    if (event.target.closest("a")) {
      closeNavigation();
    }
  });
}

function closeMegaMenu() {
  if (!equipmentTrigger || !megaMenu) return;
  equipmentTrigger.setAttribute("aria-expanded", "false");
  megaMenu.hidden = true;
  megaMenu.classList.remove("is-open");
}

function closeNavigation() {
  if (menuButton && navigation) {
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.setAttribute("aria-label", openMenuLabel);
    navigation.classList.remove("is-open");
  }
  closeMegaMenu();
}

if (equipmentTrigger && megaMenu) {
  equipmentTrigger.addEventListener("click", () => {
    const expanded = equipmentTrigger.getAttribute("aria-expanded") === "true";
    equipmentTrigger.setAttribute("aria-expanded", String(!expanded));
    megaMenu.hidden = expanded;
    megaMenu.classList.toggle("is-open", !expanded);
  });

  document.addEventListener("click", (event) => {
    if (!event.target.closest(".nav-item--mega")) closeMegaMenu();
  });

}

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const navigationWasOpen = menuButton?.getAttribute("aria-expanded") === "true";
  const megaMenuWasOpen = equipmentTrigger?.getAttribute("aria-expanded") === "true";
  if (!navigationWasOpen && !megaMenuWasOpen) return;
  closeNavigation();
  if (navigationWasOpen) menuButton?.focus();
  else equipmentTrigger?.focus();
});

document.querySelectorAll("[data-open-dialog]").forEach((trigger) => {
  trigger.addEventListener("click", (event) => {
    const dialog = document.getElementById(trigger.dataset.openDialog);
    if (dialog instanceof HTMLDialogElement) {
      event.preventDefault();
      if (!dialog.open) dialog.showModal();
    }
  });
});

document.querySelectorAll("[data-close-dialog]").forEach((trigger) => {
  trigger.addEventListener("click", () => {
    const dialog = trigger.closest("dialog");
    if (dialog instanceof HTMLDialogElement && dialog.open) dialog.close();
  });
});

document.querySelectorAll("dialog.ui-modal").forEach((dialog) => {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
});

const sameBillingAddress = document.querySelector("[data-billing-same]");
const billingFields = document.querySelector("#billing-fields");
if (sameBillingAddress && billingFields) {
  const updateBillingFields = () => {
    billingFields.hidden = sameBillingAddress.checked;
    billingFields.querySelectorAll("input, textarea").forEach((field) => {
      field.required = !sameBillingAddress.checked;
    });
  };
  sameBillingAddress.addEventListener("change", updateBillingFields);
  updateBillingFields();
}

const mainProductImage = document.querySelector("#product-main-image");
if (mainProductImage) {
  document.querySelectorAll("[data-gallery-src]").forEach((thumbnail) => {
    thumbnail.addEventListener("click", () => {
      mainProductImage.src = thumbnail.dataset.gallerySrc;
      mainProductImage.alt = thumbnail.dataset.galleryAlt || "";
      document.querySelectorAll("[data-gallery-src]").forEach((item) => {
        const active = item === thumbnail;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
      });
    });
  });
}

const revealTargets = document.querySelectorAll(
  ".intro-strip, .category-card, .section-heading, .product-card, .service-band, .closing-cta, .form-card, .detail-footnote, .why-card, .resource-card, .solution-card, .service-detail-card, .tmcorp-clientele-grid > article, .tmcorp-fact-grid > div",
);

if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const revealObserver = new IntersectionObserver(
    (entries, observer) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.12 },
  );

  revealTargets.forEach((target, index) => {
    target.style.setProperty("--reveal-delay", `${(index % 4) * 65}ms`);
    target.setAttribute("data-reveal", "");
    revealObserver.observe(target);
  });
}
