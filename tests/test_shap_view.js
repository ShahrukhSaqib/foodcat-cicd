"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const page = fs.readFileSync(path.join(root, "web/index.html"), "utf8");
const privateReport = path.join(root, "data/foodcat-held-out-verification.json");
const demo = {
  Delivery_person_Age: 31, Delivery_person_Ratings: 4.7, Restaurant_latitude: 12.935,
  Restaurant_longitude: 77.615, Weather_conditions: "Sunny", Road_traffic_density: "Medium",
  Vehicle_condition: 0, Type_of_order: "Buffet", Type_of_vehicle: "motorcycle",
  multiple_deliveries: 1, Festival: "No", City: "Metropolitian", distance_km: 11,
  Order_hour: 17, Pickup_delay: 10, Day_of_week: "Wednesday",
};
const values = Object.keys(demo).map((feature, index) => ({
  feature, value: [4.25, -6.75, 0, 0.001234567890123456][index % 4],
}));
const baseline = 26.821156372839162;
const total = baseline + values.reduce((sum, entry) => sum + entry.value, 0);
const shap = {
  black_box_prediction_minutes: total + 3.552713678800501e-15,
  baseline_minutes: baseline,
  reconstructed_prediction_minutes: total,
  reconstruction_error_minutes: 3.552713678800501e-15,
  shap_values: values,
};
const response = (value, status = 200) => ({ok: status === 200, status, json: async () => value});
const prediction = (minutes) => response({model: "LightGBM", predicted_delivery_time_minutes: minutes});

function element() {
  const listeners = {};
  return {
    value: "", textContent: "", children: [], style: {},
    addEventListener(event, cb) { (listeners[event] ??= []).push(cb); },
    async fire(event) { for (const cb of listeners[event] ?? []) await cb({preventDefault() {}}); },
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children = []; this.textContent = ""; },
    setAttribute() {},
    add() {},
  };
}

function dashboard(features = demo) {
  const nodes = Object.fromEntries([...page.matchAll(/<[^>]+id="([^"]+)"([^>]*)>/g)].map(
    ([, id, attributes]) => [id, {...element(), hidden: /\bhidden\b/.test(attributes)}],
  ));
  const fields = Object.fromEntries(Object.entries(features).map(([name, value]) => [name, {
    name, value: String(value), numerical: typeof value === "number",
    get valueAsNumber() { return Number(this.value); },
  }]));
  const form = nodes["delivery-form"];
  const button = element();
  form.elements = {namedItem: (name) => fields[name]};
  form.querySelector = () => button;
  form.querySelectorAll = () => Object.values(fields).filter((field) => field.numerical);
  form.reportValidity = () => true;
  nodes["advanced-inputs"].contains = () => false;
  const calls = [];
  let transport = (url) => url === "/api/predict" ? prediction(shap.black_box_prediction_minutes) : response(shap);
  const context = vm.createContext({
    AbortController, Option: class {},
    document: {getElementById: (id) => nodes[id], createElement: element},
    FormData: class {
      [Symbol.iterator]() { return Object.values(fields).map(({name, value}) => [name, value])[Symbol.iterator](); }
    },
    async fetch(url, options) {
      if (url === "/api/version") return response(null, 404);
      calls.push({url, ...options});
      return transport(url, options);
    },
  });
  for (const file of ["delivery-demo.js", "lime-view.js", "shap-view.js", "comparison-view.js", "app.js"]) {
    vm.runInContext(fs.readFileSync(path.join(root, "web", file), "utf8"), context);
  }
  return {
    context, calls, fields, nodes, form,
    handle(fn) { transport = fn; },
    predict: () => form.fire("submit"),
    explain: () => nodes["explain-shap"].fire("click"),
    explainLime: () => nodes["explain-lime"].fire("click"),
    compare: () => nodes["compare-explanations"].fire("click"),
  };
}

test("requests SHAP explicitly with a byte-for-byte prediction snapshot", async () => {
  const view = dashboard();
  assert(view.nodes["shap-explanation"].hidden);
  await view.explain();
  assert.equal(view.calls.length, 0);
  await view.predict();
  assert(!view.nodes["shap-explanation"].hidden);
  assert.equal(view.calls.length, 1);
  view.fields.distance_km.value = "17"; // No input event; the saved prediction snapshot must still win.
  await view.explain();
  assert.deepEqual(view.calls.map((call) => call.url), ["/api/predict", "/api/explain/shap"]);
  assert.equal(view.calls[1].method, "POST");
  assert.equal(view.calls[0].body, view.calls[1].body);
  assert.deepEqual(JSON.parse(view.calls[1].body), demo);
});

test("draws cumulative signed steps and keeps the original table order and precision", async () => {
  const view = dashboard();
  await view.predict();
  await view.explain();
  const {nodes} = view;
  assert.equal(nodes["shap-baseline"].textContent, baseline.toFixed(2) + " minutes");
  assert.equal(nodes["shap-black-box"].textContent, shap.black_box_prediction_minutes.toFixed(2) + " minutes");
  assert.equal(nodes["shap-reconstructed"].textContent, total.toFixed(2) + " minutes");
  assert.equal(nodes["shap-error"].textContent, "3.553e-15 min");
  const chart = nodes["shap-waterfall"].children;
  assert.equal(chart.length, 18);
  assert.equal(chart[0].children[0].textContent, "Background baseline");
  assert.equal(chart.at(-1).children[0].textContent, "Reconstructed prediction");
  assert.match(chart[1].children[1].children[0].className, /shap-negative/);
  assert(chart.some((step) => /shap-positive/.test(step.children[1].children[0].className)));
  assert.equal(chart.at(-2).children[2].textContent, "0 min");
  assert.match(chart.at(-2).children[1].children[0].className, /shap-point/);
  const originalOrder = values.map((entry) => entry.feature);
  const table = nodes["shap-value-rows"].children;
  assert.deepEqual(table.map((row) => row.children[0].textContent), originalOrder);
  assert.deepEqual(table.map((row) => Number(row.children[1].textContent)), values.map((entry) => entry.value));

  view.context.resultForTest = shap;
  const steps = Array.from(vm.runInContext("shapWaterfallSteps(resultForTest)", view.context));
  const ranked = [...values].sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
  let running = baseline;
  assert.equal(steps[0].to, baseline);
  for (const [index, entry] of ranked.entries()) {
    const step = steps[index + 1];
    assert.equal(step.from, running);
    assert.equal(step.value, entry.value);
    running += entry.value;
    assert.equal(step.to, running);
    assert.equal(chart[index + 1].children[2].children[0].textContent, "Total " + running.toFixed(2) + " min");
  }
  assert(Math.abs(running - total) < 1e-12);
  assert.equal(steps.at(-1).to, total);
});

test("shows loading, prevents duplicates, and drops stale responses after invalidation", async () => {
  for (const invalidate of [
    (view) => view.form.fire("input"),
    (view) => view.form.fire("reset"),
    (view) => {
      view.nodes["scenario-profile"].value = "FC-1002";
      return view.nodes["scenario-profile"].fire("change");
    },
  ]) {
    const view = dashboard();
    let finish;
    view.handle((url) => url === "/api/predict" ? prediction(total)
      : new Promise((resolve) => { finish = resolve; }));
    await view.predict();
    const pending = view.explain();
    assert(view.nodes["explain-shap"].disabled);
    assert.match(view.nodes["shap-status"].textContent, /may take some time/);
    await view.explain();
    assert.equal(view.calls.length, 2);
    await invalidate(view);
    assert(view.nodes["shap-explanation"].hidden);
    assert(view.calls[1].signal.aborted);
    await view.predict();
    finish(response(shap));
    await pending;
    assert(view.nodes["shap-result"].hidden);
    assert.equal(view.nodes["shap-waterfall"].children.length, 0);
    assert.equal(view.nodes["shap-status"].textContent, "");
    assert.equal(view.calls.length, 3);
  }
});

test("handles busy and failed requests, retries, and resets a rendered explanation", async () => {
  const view = dashboard();
  await view.predict();
  for (const [handler, message] of [
    [() => response(null, 503), /Another SHAP calculation is running/],
    [() => response({error: "City is required."}, 400), /City is required/],
    [() => response({error: "Private details"}, 500), /Could not generate/],
    [() => {throw new TypeError("Network failure");}, /Could not reach/],
    [() => response({...shap, shap_values: values.slice(1)}), /invalid SHAP result/],
  ]) {
    view.handle(handler);
    await view.explain();
    assert.match(view.nodes["shap-status"].textContent, message);
    assert(view.nodes["shap-result"].hidden);
    assert.equal(view.nodes["explain-shap"].disabled, false);
    assert.equal(view.nodes["prediction-result"].hidden, false);
  }
  view.handle(() => response(shap));
  await view.explain();
  assert(!view.nodes["shap-result"].hidden);
  await view.form.fire("reset");
  assert(view.nodes["shap-explanation"].hidden);
  assert.equal(view.nodes["shap-value-rows"].children.length, 0);
});

test("renders all five verified local SHAP exports without recomputing them", {
  skip: !fs.existsSync(privateReport) ? "Local private export unavailable" : false,
}, async () => {
  const rows = JSON.parse(fs.readFileSync(privateReport, "utf8")).observations;
  assert.equal(rows.length, 5);
  for (const row of rows) {
    const view = dashboard(row.features);
    const record = row.recorded;
    const result = {
      black_box_prediction_minutes: Number(record["Black-box Prediction"]),
      baseline_minutes: Number(record["SHAP Baseline"]),
      reconstructed_prediction_minutes: Number(record["SHAP Reconstructed Prediction"]),
      reconstruction_error_minutes: Number(record["SHAP Reconstruction Error"]),
      shap_values: Object.entries(row.feature_explanations).map(
        ([feature, item]) => ({feature, value: Number(item["SHAP Value"])}),
      ),
    };
    view.handle((url) => url === "/api/predict" ? prediction(result.black_box_prediction_minutes) : response(result));
    await view.predict();
    await view.explain();
    assert.deepEqual(JSON.parse(view.calls[1].body), row.features);
    assert.equal(view.calls[1].body, view.calls[0].body);
    const table = view.nodes["shap-value-rows"].children;
    assert.deepEqual(table.map((item) => ({
      feature: item.children[0].textContent, value: Number(item.children[1].textContent),
    })), result.shap_values);
    view.context.resultForTest = result;
    const lastContribution = vm.runInContext("shapWaterfallSteps(resultForTest).at(-2).to", view.context);
    assert(Math.abs(lastContribution - result.reconstructed_prediction_minutes) < 1e-12);
    assert.equal(view.nodes["shap-reconstructed"].textContent, result.reconstructed_prediction_minutes.toFixed(2) + " minutes");
  }
});

const lime = {
  black_box_prediction_minutes: shap.black_box_prediction_minutes,
  surrogate_prediction_minutes: 23.1,
  fidelity: 0.5,
  coefficients: values.map(({feature, value}) => ({feature, coefficient: value})),
};
const comparison = {
  source: "client_supplied",
  lime_top_three: ["Festival", "Road_traffic_density", "Delivery_person_Ratings"],
  shap_top_three: ["Delivery_person_Age", "Road_traffic_density", "distance_km"],
  shared_features: ["Road_traffic_density"],
  feature_agreement: 1 / 3,
  comparable_features: ["Road_traffic_density"],
  directional_agreement: 1,
};

function explanationRoutes(url, comparable = comparison) {
  if (url === "/api/predict") return prediction(shap.black_box_prediction_minutes);
  if (url === "/api/explain/lime") return response(lime);
  if (url === "/api/explain/shap") return response(shap);
  return response(comparable);
}

test("compares the two displayed results and submits the same prediction snapshot without recomputing", async () => {
  const view = dashboard();
  view.handle((url) => explanationRoutes(url));
  await view.predict();
  await view.explain();
  await view.compare();
  assert(view.nodes["compare-explanations"].disabled);
  assert(view.nodes["comparison-result"].hidden);
  await view.explainLime();
  assert(!view.nodes["compare-explanations"].disabled);
  assert(view.nodes["comparison-result"].hidden);
  await view.compare();
  assert.deepEqual(view.calls.map(({url}) => url),
    ["/api/predict", "/api/explain/shap", "/api/explain/lime", "/api/explain/compare"]);
  const body = JSON.parse(view.calls[3].body);
  assert.equal(JSON.stringify(body.shap.features), view.calls[0].body);
  assert.equal(JSON.stringify(body.lime.features), view.calls[0].body);
  assert.deepEqual(body.lime.coefficients, lime.coefficients);
  assert.deepEqual(body.shap.shap_values, shap.shap_values);
  assert.equal(view.nodes["comparison-lime-top"].textContent, "Festival, Road traffic, Rider rating");
  assert.equal(view.nodes["comparison-shap-top"].textContent, "Rider age, Road traffic, Delivery distance");
  assert.equal(view.nodes["comparison-shared"].textContent, "Road traffic");
  assert.equal(view.nodes["comparison-comparable"].textContent, "Road traffic");
  assert.equal(view.nodes["comparison-feature-agreement"].textContent, "33.3%");
  assert.equal(view.nodes["comparison-directional-agreement"].textContent, "100%");
});

test("shows zero agreement and undefined direction, then clears both on reset or regeneration", async () => {
  const view = dashboard();
  view.handle((url) => explanationRoutes(url, {
    ...comparison,
    shap_top_three: ["Delivery_person_Age", "distance_km", "City"],
    shared_features: [], comparable_features: [], feature_agreement: 0, directional_agreement: null,
  }));
  await view.predict();
  await view.explainLime();
  await view.explain();
  await view.compare();
  assert.equal(view.nodes["comparison-shared"].textContent, "None");
  assert.equal(view.nodes["comparison-comparable"].textContent, "None");
  assert.equal(view.nodes["comparison-feature-agreement"].textContent, "0%");
  assert.equal(view.nodes["comparison-directional-agreement"].textContent, "N/A");
  await view.explainLime();
  assert(view.nodes["comparison-result"].hidden);
  await view.form.fire("reset");
  assert(view.nodes["explanation-comparison"].hidden);
  await view.compare();
  assert.equal(view.calls.filter((call) => call.url === "/api/explain/compare").length, 1);
});

test("aborts a stale comparison on scenario selection and suppresses duplicate requests", async () => {
  const view = dashboard();
  let finish;
  view.handle((url) => url === "/api/explain/compare"
    ? new Promise((resolve) => { finish = resolve; })
    : explanationRoutes(url));
  await view.predict();
  await view.explainLime();
  await view.explain();
  const pending = view.compare();
  assert(view.nodes["compare-explanations"].disabled);
  await view.compare();
  assert.equal(view.calls.length, 4);
  view.nodes["scenario-profile"].value = "FC-1002";
  await view.nodes["scenario-profile"].fire("change");
  assert(view.calls[3].signal.aborted);
  await view.predict();
  finish(response(comparison));
  await pending;
  assert(view.nodes["comparison-result"].hidden);
  assert(view.nodes["compare-explanations"].disabled);
});

test("keeps both explanations available when comparison fails and permits retry", async () => {
  const view = dashboard();
  view.handle((url) => url === "/api/explain/compare"
    ? response({error: "LIME and SHAP must use the same delivery features."}, 400)
    : explanationRoutes(url));
  await view.predict();
  await view.explainLime();
  await view.explain();
  await view.compare();
  assert.match(view.nodes["comparison-status"].textContent, /same delivery features/);
  assert(view.nodes["comparison-result"].hidden);
  assert(!view.nodes["lime-result"].hidden && !view.nodes["shap-result"].hidden);
  assert(!view.nodes["compare-explanations"].disabled);
  view.handle((url) => explanationRoutes(url));
  await view.compare();
  assert(!view.nodes["comparison-result"].hidden);
});
