"use strict";

const deliveryFeatureLabels = {
  Delivery_person_Age: "Rider age",
  Delivery_person_Ratings: "Rider rating",
  Restaurant_latitude: "Restaurant latitude",
  Restaurant_longitude: "Restaurant longitude",
  Weather_conditions: "Weather",
  Road_traffic_density: "Road traffic",
  Vehicle_condition: "Vehicle condition",
  Type_of_order: "Order type",
  Type_of_vehicle: "Vehicle type",
  multiple_deliveries: "Multiple deliveries",
  Festival: "Festival",
  City: "City type",
  distance_km: "Delivery distance",
  Order_hour: "Order hour",
  Pickup_delay: "Known pickup delay",
  Day_of_week: "Day of the week",
};

function limeFidelityLabel(fidelity) {
  if (fidelity === null) return "Fidelity is undefined for this explanation.";
  if (fidelity <= 0.50) return "Poor fidelity";
  if (fidelity < 0.70) return "Moderate fidelity";
  return "Good or excellent fidelity";
}

function isLimeResult(result) {
  if (!Number.isFinite(result?.black_box_prediction_minutes) ||
      !Number.isFinite(result.surrogate_prediction_minutes) ||
      (result.fidelity !== null && !Number.isFinite(result.fidelity)) ||
      !Array.isArray(result.coefficients) ||
      result.coefficients.length !== Object.keys(deliveryFeatureLabels).length) {
    return false;
  }
  return result.coefficients.every(
    (entry) => Object.hasOwn(deliveryFeatureLabels, entry?.feature) && Number.isFinite(entry.coefficient),
  ) && new Set(result.coefficients.map((entry) => entry.feature)).size === result.coefficients.length;
}

function signedExplanationValue(value) {
  return (value > 0 ? "+" : "") + String(value);
}

function renderLimeCoefficients(coefficients, chart, tableBody) {
  const ranked = [...coefficients].sort((a, b) => Math.abs(b.coefficient) - Math.abs(a.coefficient));
  const maxMagnitude = Math.abs(ranked[0].coefficient) || 1;
  chart.replaceChildren();
  tableBody.replaceChildren();

  for (const {feature, coefficient} of ranked) {
    const row = document.createElement("li");
    row.className = "lime-chart-row";
    const name = document.createElement("span");
    name.textContent = deliveryFeatureLabels[feature];
    const track = document.createElement("span");
    track.className = "lime-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("span");
    bar.className = coefficient < 0 ? "lime-bar lime-negative" : "lime-bar lime-positive";
    bar.style.width = (Math.abs(coefficient) / maxMagnitude * 50) + "%";
    track.append(bar);
    const value = document.createElement("span");
    value.className = "lime-chart-value";
    value.textContent = signedExplanationValue(Number(coefficient.toPrecision(4)));
    row.append(name, track, value);
    chart.append(row);
  }

  for (const {feature, coefficient} of coefficients) {
    const row = document.createElement("tr");
    const name = document.createElement("th");
    name.scope = "row";
    name.textContent = feature;
    const value = document.createElement("td");
    value.textContent = signedExplanationValue(coefficient);
    row.append(name, value);
    tableBody.append(row);
  }
}

function setupLimeExplanation(onResult) {
  const section = document.getElementById("lime-explanation");
  const button = document.getElementById("explain-lime");
  const status = document.getElementById("lime-status");
  const resultPanel = document.getElementById("lime-result");
  const blackBox = document.getElementById("lime-black-box");
  const surrogate = document.getElementById("lime-surrogate");
  const fidelity = document.getElementById("lime-fidelity");
  const interpretation = document.getElementById("lime-fidelity-label");
  const chart = document.getElementById("lime-chart");
  const tableBody = document.getElementById("lime-coefficient-rows");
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
    for (const element of [blackBox, surrogate, fidelity, interpretation, chart, tableBody]) {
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
    status.textContent = "Generating LIME explanation…";
    onResult(body, null);

    try {
      const response = await fetch("/api/explain/lime", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        signal: request.signal,
      });
      const result = await response.json().catch(() => null);
      if (pendingExplanation !== request) return;

      if (!response.ok) {
        status.textContent = response.status === 400 && typeof result?.error === "string"
          ? result.error
          : "Could not generate a LIME explanation. Please try again.";
        return;
      }
      if (!isLimeResult(result)) {
        status.textContent = "The explanation service returned an invalid result. Please try again.";
        return;
      }

      blackBox.textContent = result.black_box_prediction_minutes.toFixed(2) + " minutes";
      surrogate.textContent = result.surrogate_prediction_minutes.toFixed(2) + " minutes";
      fidelity.textContent = result.fidelity === null ? "N/A" : String(result.fidelity);
      interpretation.textContent = limeFidelityLabel(result.fidelity);
      renderLimeCoefficients(result.coefficients, chart, tableBody);
      resultPanel.hidden = false;
      status.textContent = "LIME explanation ready.";
      onResult(body, result.coefficients);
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
