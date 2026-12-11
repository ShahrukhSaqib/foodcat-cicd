"use strict";

const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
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
const prediction = {predicted_delivery_time_minutes: 29.043091128212154, model: "LightGBM"};
const lime = {
  black_box_prediction_minutes: 29.043091128212154, surrogate_prediction_minutes: 25.74834509811,
  fidelity: 0.50,
  coefficients: Object.keys(demo).map((feature, i) => ({
    feature, coefficient: i === 0 ? 0 : i === 1 ? -0.0000000123456789012345 : i - 9.12567890123456,
  })),
};

function element() {
  const listeners = {};
  return {
    value: "", textContent: "", children: [], style: {},
    addEventListener(event, listener) { (listeners[event] ??= []).push(listener); },
    async fire(event) { for (const listener of listeners[event] ?? []) await listener({preventDefault() {}}); },
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children = []; this.textContent = ""; },
    setAttribute() {},
    add() {},
  };
}

const response = (value, status = 200) => ({ok: status === 200, status, json: async () => value});

function dashboard(features = demo) {
  const nodes = Object.fromEntries([...page.matchAll(/<[^>]+id="([^"]+)"([^>]*)>/g)].map(
    ([, id, attributes]) => [id, {...element(), hidden: /\bhidden\b/.test(attributes)}],
  ));
  const fields = Object.fromEntries(Object.entries(features).map(([name, value]) => [name, {
    name, value: String(value), numerical: typeof value === "number",
    get valueAsNumber() { return Number(this.value); },
  }]));
  const form = nodes["delivery-form"];
  form.elements = {namedItem: (name) => fields[name]};
  const predictButton = element();
  form.querySelector = () => predictButton;
  form.querySelectorAll = () => Object.values(fields).filter((field) => field.numerical);
  form.reportValidity = () => true;
  nodes["advanced-inputs"].contains = () => false;
  const calls = [];
  let handler = (url) => response(url === "/api/predict" ? prediction : lime);
  const context = vm.createContext({
    AbortController, Option: class {},
    document: {getElementById: (id) => nodes[id], createElement: element},
    FormData: class {
      [Symbol.iterator]() { return Object.values(fields).map(({name, value}) => [name, value])[Symbol.iterator](); }
    },
    async fetch(url, options) {
      if (url === "/api/version") return response(null, 404);
      calls.push({url, ...options});
      return handler(url, options);
    },
  });
  for (const name of ["delivery-demo.js", "lime-view.js", "shap-view.js", "comparison-view.js", "app.js"]) {
    vm.runInContext(fs.readFileSync(path.join(root, "web", name), "utf8"), context);
  }
  return {
    calls, nodes, context, form, fields,
    handle(fn) { handler = fn; },
    predict: () => form.fire("submit"),
    explain: () => nodes["explain-lime"].fire("click"),
  };
}

test("sends the exact displayed prediction snapshot and renders the ordered coefficients", async () => {
  const view = dashboard();
  await view.explain();
  assert.equal(view.calls.length, 0);
  await view.predict();
  assert(!view.nodes["lime-explanation"].hidden);
  assert.equal(view.calls.length, 1);
  view.fields.distance_km.value = "17"; // Change the DOM without firing an input event.
  await view.explain();
  assert.deepEqual(view.calls.map((call) => call.url), ["/api/predict", "/api/explain/lime"]);
  assert.equal(view.calls[0].body, view.calls[1].body);
  assert.deepEqual(JSON.parse(view.calls[1].body), demo);
  assert.equal(view.nodes["lime-black-box"].textContent, "29.04 minutes");
  assert.equal(view.nodes["lime-surrogate"].textContent, "25.75 minutes");
  assert.equal(view.nodes["lime-fidelity"].textContent, "0.5");
  const chart = view.nodes["lime-chart"].children;
  assert.equal(chart.length, 16);
  assert.deepEqual(chart.map((row) => row.children[2].textContent), [...lime.coefficients]
    .sort((a, b) => Math.abs(b.coefficient) - Math.abs(a.coefficient))
    .map(({coefficient}) => (coefficient > 0 ? "+" : "") + Number(coefficient.toPrecision(4))));
  assert.match(chart[0].children[1].children[0].className, /lime-negative/);
  assert(chart.some((row) => /lime-positive/.test(row.children[1].children[0].className)
    && parseFloat(row.children[1].children[0].style.width) > 0));
  assert.equal(chart.at(-1).children[1].children[0].style.width, "0%");
  const table = view.nodes["lime-coefficient-rows"].children;
  assert.deepEqual(table.map((r) => r.children[0].textContent), Object.keys(demo));
  assert.deepEqual(table.map((r) => Number(r.children[1].textContent)), lime.coefficients.map((r) => r.coefficient));
});

test("shows N/A and uses the notebook's fidelity thresholds", async () => {
  const view = dashboard();
  for (const [value, label] of [[-0.01, "Poor fidelity"], [0.50, "Poor fidelity"],
    [0.50001, "Moderate fidelity"], [0.69999, "Moderate fidelity"], [0.70, "Good or excellent fidelity"]]) {
    assert.equal(vm.runInContext("limeFidelityLabel(" + value + ")", view.context), label);
  }
  view.handle((url) => url === "/api/predict" ? response(prediction) : response({...lime, fidelity: null}));
  await view.predict();
  await view.explain();
  assert.equal(view.nodes["lime-fidelity"].textContent, "N/A");
});

test("blocks duplicates and clears outdated requests on input, reset, and scenario selection", async () => {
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
    view.handle((url) => url === "/api/predict" ? response(prediction)
      : new Promise((resolve) => { finish = resolve; }));
    await view.predict();
    const pending = view.explain();
    assert(view.nodes["explain-lime"].disabled);
    assert.match(view.nodes["lime-status"].textContent, /Generating/);
    await view.explain();
    assert.equal(view.calls.length, 2);
    await invalidate(view);
    assert(view.calls[1].signal.aborted);
    await view.predict();
    finish(response(lime));
    await pending;
    assert(view.nodes["lime-result"].hidden);
    assert.equal(view.nodes["lime-chart"].children.length, 0);
    assert.equal(view.nodes["lime-status"].textContent, "");
    assert.equal(view.calls.length, 3);
  }
});

test("shows errors and allows retry without losing the displayed prediction", async () => {
  const view = dashboard();
  await view.predict();
  for (const [handler, message] of [
    [() => response({error: "Invalid delivery features."}, 400), /Invalid delivery features/],
    [() => response({error: "Private details"}, 500), /Could not generate/],
    [() => {throw new TypeError("Network failure");}, /Could not reach/],
    [() => response({...lime, coefficients: []}), /invalid result/],
  ]) {
    view.handle(handler);
    await view.explain();
    assert.match(view.nodes["lime-status"].textContent, message);
    assert(view.nodes["lime-result"].hidden);
    assert.equal(view.nodes["explain-lime"].disabled, false);
    assert.equal(view.nodes["prediction-time"].textContent, "29.04 minutes");
  }
  view.handle(() => response(lime));
  await view.explain();
  assert(!view.nodes["lime-result"].hidden);
  await view.form.fire("reset");
  assert(view.nodes["lime-explanation"].hidden);
  assert.equal(view.nodes["lime-coefficient-rows"].children.length, 0);
});

const python = process.env.FOODCAT_LIME_TEST_PYTHON;
test("renders Flask responses for the five local notebook observations", {
  skip: !python || !fs.existsSync(privateReport) ? "Local Python interpreter or private export unavailable" : false,
}, async () => {
  const rows = JSON.parse(fs.readFileSync(privateReport, "utf8")).observations;
  const run = spawnSync(python, ["-B", "-c", [
    "import json, sys",
    "from foodcat.gateway import create_app",
    "client = create_app().test_client()",
    "results = []",
    "for features in json.load(sys.stdin):",
    "    prediction = client.post('/api/predict', json=features)",
    "    explanation = client.post('/api/explain/lime', json=features)",
    "    assert prediction.status_code == explanation.status_code == 200",
    "    results.append([prediction.get_json(), explanation.get_json()])",
    "print(json.dumps(results))",
  ].join("\n")], {cwd: root, input: JSON.stringify(rows.map((row) => row.features)), encoding: "utf8", timeout: 30000});
  assert.equal(run.status, 0, run.stderr);
  const results = JSON.parse(run.stdout);
  assert.equal(rows.length, 5);
  for (const [i, row] of rows.entries()) {
    const view = dashboard(row.features);
    const [predictionResult, explanation] = results[i];
    view.handle((url, options) => {
      assert.deepEqual(JSON.parse(options.body), row.features);
      return response(url === "/api/predict" ? predictionResult : explanation);
    });
    await view.predict();
    await view.explain();
    const {nodes} = view;
    assert.equal(view.calls[1].body, view.calls[0].body);
    assert.equal(nodes["lime-black-box"].textContent, explanation.black_box_prediction_minutes.toFixed(2) + " minutes");
    assert.equal(nodes["lime-surrogate"].textContent, explanation.surrogate_prediction_minutes.toFixed(2) + " minutes");
    assert.equal(Number(nodes["lime-fidelity"].textContent), Number(row.recorded["LIME Fidelity"]));
    const rendered = nodes["lime-coefficient-rows"].children;
    assert.equal(rendered.length, 16);
    for (const [j, entry] of explanation.coefficients.entries()) {
      assert.equal(rendered[j].children[0].textContent, entry.feature);
      assert.equal(Number(rendered[j].children[1].textContent), entry.coefficient);
      assert(Math.abs(entry.coefficient - Number(row.feature_explanations[entry.feature]["LIME Coefficient"])) < 1e-12);
    }
  }
});
