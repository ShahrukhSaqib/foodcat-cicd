"use strict";

function setupExplanationComparison() {
  const section = document.getElementById("explanation-comparison");
  const button = document.getElementById("compare-explanations");
  const status = document.getElementById("comparison-status");
  const panel = document.getElementById("comparison-result");
  const featureLists = {
    lime_top_three: document.getElementById("comparison-lime-top"),
    shap_top_three: document.getElementById("comparison-shap-top"),
    shared_features: document.getElementById("comparison-shared"),
    comparable_features: document.getElementById("comparison-comparable"),
  };
  const featureAgreement = document.getElementById("comparison-feature-agreement");
  const directionalAgreement = document.getElementById("comparison-directional-agreement");
  const values = {lime: null, shap: null};
  const waiting = "Generate LIME and SHAP for this prediction to compare them.";
  let predictionBody = null;
  let pending = null;

  function invalidateResult() {
    pending?.abort();
    pending = null;
    panel.hidden = true;
    for (const element of [...Object.values(featureLists), featureAgreement, directionalAgreement]) {
      element.textContent = "";
    }
  }

  function clear() {
    invalidateResult();
    predictionBody = null;
    values.lime = null;
    values.shap = null;
    section.hidden = true;
    button.disabled = true;
    status.textContent = "";
  }

  function showForPrediction(body) {
    predictionBody = body;
    section.hidden = false;
    status.textContent = waiting;
  }

  function setResult(method, body, result) {
    if (predictionBody === null || body !== predictionBody) return;
    invalidateResult();
    values[method] = result;
    button.disabled = !values.lime || !values.shap;
    status.textContent = button.disabled ? waiting : "";
  }

  function renderComparison(result) {
    const isFeatureList = (list) =>
      Array.isArray(list) && list.every((name) => Object.hasOwn(deliveryFeatureLabels, name));
    if (result?.source !== "client_supplied" ||
        !Object.keys(featureLists).every((key) => isFeatureList(result[key])) ||
        !Number.isFinite(result.feature_agreement) ||
        (result.directional_agreement !== null && !Number.isFinite(result.directional_agreement))) {
      return false;
    }

    for (const [key, element] of Object.entries(featureLists)) {
      element.textContent = result[key].map((name) => deliveryFeatureLabels[name]).join(", ") || "None";
    }
    const percent = (value) => Number((value * 100).toFixed(1)) + "%";
    featureAgreement.textContent = percent(result.feature_agreement);
    directionalAgreement.textContent = result.directional_agreement === null
      ? "N/A"
      : percent(result.directional_agreement);
    panel.hidden = false;
    return true;
  }

  button.addEventListener("click", async () => {
    if (pending || predictionBody === null || !values.lime || !values.shap) return;
    const request = new AbortController();
    pending = request;
    button.disabled = true;
    panel.hidden = true;
    status.textContent = "Comparing explanations…";
    const features = JSON.parse(predictionBody);

    try {
      const response = await fetch("/api/explain/compare", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          lime: {features, coefficients: values.lime},
          shap: {features, shap_values: values.shap},
        }),
        signal: request.signal,
      });
      const result = await response.json().catch(() => null);
      if (pending !== request) return;

      if (!response.ok) {
        status.textContent = response.status === 400 && typeof result?.error === "string"
          ? result.error
          : "Could not compare the explanations. Please try again.";
      } else if (renderComparison(result)) {
        status.textContent = "Comparison ready.";
      } else {
        status.textContent = "The comparison service returned an invalid result.";
      }
    } catch {
      if (pending === request) {
        status.textContent = "Could not reach the comparison service. Please try again.";
      }
    } finally {
      if (pending === request) {
        pending = null;
        button.disabled = false;
      }
    }
  });

  return {clear, showForPrediction, setResult};
}
