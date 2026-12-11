"use strict";

function versionText(version) {
  if (version.build === "local") return "Version " + version.version + " (local copy)";
  return "Version " + version.version + ", build " + version.build +
    (version.commit ? " (commit " + version.commit + ")" : "");
}

async function loadVersion() {
  try {
    const reply = await fetch("/api/version");
    if (!reply.ok) return;
    const version = await reply.json();
    const footerVersion = document.getElementById("version");
    footerVersion.append(document.createTextNode(versionText(version)));
    footerVersion.hidden = false;
  } catch {
    // The page is still usable if build information is unavailable.
  }
}

function readDeliveryFeatures(form) {
  const features = Object.fromEntries(new FormData(form));
  for (const field of form.querySelectorAll('input[type="number"], select[data-numeric]')) {
    features[field.name] = Number(field.value);
  }
  return features;
}

const deliveryForm = document.getElementById("delivery-form");
const formStatus = document.getElementById("delivery-form-status");

deliveryForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const features = readDeliveryFeatures(deliveryForm);
  const hasInvalidNumber = Object.values(features).some(
    (value) => typeof value === "number" && !Number.isFinite(value),
  );
  formStatus.textContent = hasInvalidNumber
    ? "Enter valid numbers for the numerical fields."
    : "Delivery details validated.";
});

function clearFormStatus() {
  formStatus.textContent = "";
}

deliveryForm.addEventListener("input", clearFormStatus);
deliveryForm.addEventListener("reset", clearFormStatus);
deliveryForm.querySelector('button[type="submit"]').disabled = false;

loadVersion();
