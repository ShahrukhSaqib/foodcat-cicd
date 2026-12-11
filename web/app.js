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
const predictButton = deliveryForm.querySelector('button[type="submit"]');
const predictionResult = document.getElementById("prediction-result");
const predictionTime = document.getElementById("prediction-time");
const predictionModel = document.getElementById("prediction-model");
const comparison = setupExplanationComparison();
const limeExplanation = setupLimeExplanation((body, values) => comparison.setResult("lime", body, values));
const shapExplanation = setupShapExplanation((body, values) => comparison.setResult("shap", body, values));
let pendingPrediction = null;

function clearPrediction() {
  pendingPrediction?.abort();
  pendingPrediction = null;
  predictButton.disabled = false;
  formStatus.textContent = "";
  predictionResult.hidden = true;
  predictionTime.textContent = "";
  predictionModel.textContent = "";
  limeExplanation.clear();
  shapExplanation.clear();
  comparison.clear();
}

deliveryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pendingPrediction || !deliveryForm.reportValidity()) return;

  clearPrediction();
  const features = readDeliveryFeatures(deliveryForm);
  const hasInvalidNumber = Object.values(features).some(
    (value) => typeof value === "number" && !Number.isFinite(value),
  );
  if (hasInvalidNumber) {
    formStatus.textContent = "Enter valid numbers for the numerical fields.";
    return;
  }

  const request = new AbortController();
  const body = JSON.stringify(features);
  pendingPrediction = request;
  predictButton.disabled = true;
  formStatus.textContent = "Predicting delivery time…";

  try {
    const response = await fetch("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      signal: request.signal,
    });
    const result = await response.json().catch(() => null);
    if (pendingPrediction !== request) return;

    if (!response.ok) {
      formStatus.textContent = response.status === 400 && typeof result?.error === "string"
        ? result.error
        : "Could not get a prediction. Please try again.";
      return;
    }

    const minutes = result?.predicted_delivery_time_minutes;
    if (!Number.isFinite(minutes) || result.model !== "LightGBM") {
      formStatus.textContent = "The prediction service returned an invalid result. Please try again.";
      return;
    }

    predictionTime.textContent = minutes.toFixed(2) + " minutes";
    predictionModel.textContent = result.model + " model";
    predictionResult.hidden = false;
    limeExplanation.showForPrediction(body);
    shapExplanation.showForPrediction(body);
    comparison.showForPrediction(body);
    formStatus.textContent = "";
  } catch {
    if (pendingPrediction === request) {
      formStatus.textContent = "Could not reach the prediction service. Please try again.";
    }
  } finally {
    if (pendingPrediction === request) {
      pendingPrediction = null;
      predictButton.disabled = false;
    }
  }
});

deliveryForm.addEventListener("input", clearPrediction);
deliveryForm.addEventListener("reset", clearPrediction);
setupDeliveryDemo(deliveryForm, clearPrediction);
predictButton.disabled = false;

loadVersion();
