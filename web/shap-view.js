"use strict";

function isShapResult(result) {
  if (!Number.isFinite(result?.baseline_minutes) ||
      !Number.isFinite(result.black_box_prediction_minutes) ||
      !Number.isFinite(result.reconstructed_prediction_minutes) ||
      !Number.isFinite(result.reconstruction_error_minutes) ||
      !Array.isArray(result.shap_values) ||
      result.shap_values.length !== Object.keys(deliveryFeatureLabels).length) {
    return false;
  }
  return result.shap_values.every(
    (entry) => Object.hasOwn(deliveryFeatureLabels, entry?.feature) && Number.isFinite(entry.value),
  ) && new Set(result.shap_values.map((entry) => entry.feature)).size === result.shap_values.length;
}

function shapWaterfallSteps(result) {
  let total = result.baseline_minutes;
  const steps = [{label: "Background baseline", from: total, to: total}];
  const ranked = [...result.shap_values].sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
  for (const {feature, value} of ranked) {
    const from = total;
    total += value;
    steps.push({label: deliveryFeatureLabels[feature], value, from, to: total});
  }
  const reconstructed = result.reconstructed_prediction_minutes;
  steps.push({label: "Reconstructed prediction", from: reconstructed, to: reconstructed});
  return steps;
}

function renderShapWaterfall(result, chart, axisMin, axisMax) {
  const steps = shapWaterfallSteps(result);
  const endpoints = steps.flatMap(({from, to}) => [from, to]);
  const minimum = Math.min(...endpoints);
  const maximum = Math.max(...endpoints);
  const position = (value) => minimum === maximum ? 50 : (value - minimum) / (maximum - minimum) * 100;
  axisMin.textContent = minimum.toFixed(2);
  axisMax.textContent = maximum.toFixed(2);
  chart.replaceChildren();

  for (const {label, value, from, to} of steps) {
    const row = document.createElement("li");
    row.className = "shap-waterfall-row";
    const name = document.createElement("span");
    name.textContent = label;
    const track = document.createElement("span");
    track.className = "shap-track";
    track.setAttribute("aria-hidden", "true");

    const bar = document.createElement("span");
    bar.style.left = Math.min(position(from), position(to)) + "%";
    if (value === undefined || value === 0) {
      bar.className = "shap-point";
    } else {
      bar.className = value < 0 ? "shap-bar shap-negative" : "shap-bar shap-positive";
      bar.style.width = Math.abs(position(to) - position(from)) + "%";
    }
    track.append(bar);

    const number = document.createElement("span");
    number.className = "shap-chart-value";
    if (value === undefined) {
      number.textContent = to.toFixed(2) + " min";
    } else {
      number.textContent = signedExplanationValue(Number(value.toPrecision(4))) + " min";
      const total = document.createElement("small");
      total.className = "shap-step-total";
      total.textContent = "Total " + to.toFixed(2) + " min";
      number.append(total);
    }
    row.append(name, track, number);
    chart.append(row);
  }
}

function renderShapTable(values, tableBody) {
  tableBody.replaceChildren();
  for (const {feature, value} of values) {
    const row = document.createElement("tr");
    const name = document.createElement("th");
    name.scope = "row";
    name.textContent = feature;
    const contribution = document.createElement("td");
    contribution.textContent = signedExplanationValue(value);
    row.append(name, contribution);
    tableBody.append(row);
  }
}

function setupShapExplanation(onResult) {
  const section = document.getElementById("shap-explanation");
  const button = document.getElementById("explain-shap");
  const status = document.getElementById("shap-status");
  const resultPanel = document.getElementById("shap-result");
  const baseline = document.getElementById("shap-baseline");
  const blackBox = document.getElementById("shap-black-box");
  const reconstructed = document.getElementById("shap-reconstructed");
  const error = document.getElementById("shap-error");
  const axisMin = document.getElementById("shap-axis-min");
  const axisMax = document.getElementById("shap-axis-max");
  const chart = document.getElementById("shap-waterfall");
  const tableBody = document.getElementById("shap-value-rows");
  let predictionBody = null;
  let pendingExplanation = null;

  function clear() {
    pendingExplanation?.abort();
    pendingExplanation = null;
    predictionBody = null;
    button.disabled = false;
    section.hidden = true;
    resultPanel.hidden = true;
    status.textContent = "";
    for (const element of [baseline, blackBox, reconstructed, error, axisMin, axisMax, chart, tableBody]) {
      element.replaceChildren();
    }
  }

  function showForPrediction(body) {
    predictionBody = body;
    section.hidden = false;
  }

  button.addEventListener("click", async () => {
    if (predictionBody === null || pendingExplanation) return;

    const request = new AbortController();
    const body = predictionBody;
    pendingExplanation = request;
    button.disabled = true;
    resultPanel.hidden = true;
    status.textContent = "Calculating exact SHAP. This may take some time.";
    onResult(body, null);

    try {
      const response = await fetch("/api/explain/shap", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        signal: request.signal,
      });
      const result = await response.json().catch(() => null);
      if (pendingExplanation !== request) return;

      if (response.status === 503) {
        status.textContent = "Another SHAP calculation is running. Please try again shortly.";
        return;
      }
      if (!response.ok) {
        status.textContent = response.status === 400 && typeof result?.error === "string"
          ? result.error
          : "Could not generate a SHAP explanation. Please try again.";
        return;
      }
      if (!isShapResult(result)) {
        status.textContent = "The explanation service returned an invalid SHAP result. Please try again.";
        return;
      }

      baseline.textContent = result.baseline_minutes.toFixed(2) + " minutes";
      blackBox.textContent = result.black_box_prediction_minutes.toFixed(2) + " minutes";
      reconstructed.textContent = result.reconstructed_prediction_minutes.toFixed(2) + " minutes";
      const difference = result.reconstruction_error_minutes;
      error.textContent = (difference > 0 && difference < 0.001 ? difference.toExponential(3) : String(difference))
        + " min";
      renderShapWaterfall(result, chart, axisMin, axisMax);
      renderShapTable(result.shap_values, tableBody);
      resultPanel.hidden = false;
      status.textContent = "SHAP explanation ready.";
      onResult(body, result.shap_values);
    } catch {
      if (pendingExplanation === request) {
        status.textContent = "Could not reach the explanation service. Please try again.";
      }
    } finally {
      if (pendingExplanation === request) {
        pendingExplanation = null;
        button.disabled = false;
      }
    }
  });

  return {clear, showForPrediction};
}
