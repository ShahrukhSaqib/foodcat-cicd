"use strict";

// Fictional profiles. Coordinate pairs are rounded summaries of nearby training locations.
const demoRestaurants = {
  saffron: {
    label: "Saffron Courtyard",
    features: { Restaurant_latitude: 12.935, Restaurant_longitude: 77.615, City: "Metropolitian" },
  },
  lantern: {
    label: "Harbour Lantern Kitchen",
    features: { Restaurant_latitude: 19.106, Restaurant_longitude: 72.833, City: "Metropolitian" },
  },
  tamarind: {
    label: "Tamarind Junction",
    features: { Restaurant_latitude: 17.427, Restaurant_longitude: 78.428, City: "Urban" },
  },
  marigold: {
    label: "Marigold Table",
    features: { Restaurant_latitude: 26.907, Restaurant_longitude: 75.794, City: "Metropolitian" },
  },
  ginger: {
    label: "Ginger & Lime Café",
    features: { Restaurant_latitude: 18.532, Restaurant_longitude: 73.868, City: "Metropolitian" },
  },
};

const demoRiders = {
  aanya: {
    label: "Aanya",
    features: { Delivery_person_Age: 31, Delivery_person_Ratings: 4.7, Vehicle_condition: 0, Type_of_vehicle: "motorcycle" },
  },
  dev: {
    label: "Dev",
    features: { Delivery_person_Age: 31, Delivery_person_Ratings: 4.6, Vehicle_condition: 1, Type_of_vehicle: "scooter" },
  },
  meera: {
    label: "Meera",
    features: { Delivery_person_Age: 34, Delivery_person_Ratings: 4.7, Vehicle_condition: 2, Type_of_vehicle: "scooter" },
  },
  kabir: {
    label: "Kabir",
    features: { Delivery_person_Age: 31, Delivery_person_Ratings: 4.7, Vehicle_condition: 1, Type_of_vehicle: "scooter" },
  },
  zoya: {
    label: "Zoya",
    features: { Delivery_person_Age: 35, Delivery_person_Ratings: 4.8, Vehicle_condition: 0, Type_of_vehicle: "motorcycle" },
  },
};

// Presets reflect observed combinations of hour, traffic, distance and delivery conditions.
const demoScenarios = {
  "FC-1001": {
    label: "Normal delivery", restaurant: "saffron", rider: "aanya",
    conditions: {
      distance_km: 11, Weather_conditions: "Sunny", Road_traffic_density: "Medium",
      Type_of_order: "Buffet", Festival: "No", multiple_deliveries: 1,
      Pickup_delay: 10, Order_hour: 17, Day_of_week: "Wednesday",
    },
  },
  "FC-1002": {
    label: "Heavy traffic delivery", restaurant: "lantern", rider: "dev",
    conditions: {
      distance_km: 13, Weather_conditions: "Cloudy", Road_traffic_density: "Jam",
      Type_of_order: "Snack", Festival: "No", multiple_deliveries: 1,
      Pickup_delay: 5, Order_hour: 20, Day_of_week: "Sunday",
    },
  },
  "FC-1003": {
    label: "Long-distance delivery", restaurant: "tamarind", rider: "meera",
    conditions: {
      distance_km: 17, Weather_conditions: "Sunny", Road_traffic_density: "Low",
      Type_of_order: "Meal", Festival: "No", multiple_deliveries: 1,
      Pickup_delay: 5, Order_hour: 23, Day_of_week: "Tuesday",
    },
  },
  "FC-1004": {
    label: "Unfavourable weather conditions", restaurant: "marigold", rider: "kabir",
    conditions: {
      distance_km: 6.1, Weather_conditions: "Stormy", Road_traffic_density: "Medium",
      Type_of_order: "Buffet", Festival: "No", multiple_deliveries: 1,
      Pickup_delay: 10, Order_hour: 16, Day_of_week: "Tuesday",
    },
  },
  "FC-1005": {
    label: "Festival rush delivery", restaurant: "ginger", rider: "zoya",
    conditions: {
      distance_km: 12.5, Weather_conditions: "Cloudy", Road_traffic_density: "Jam",
      Type_of_order: "Drinks", Festival: "Yes", multiple_deliveries: 1,
      Pickup_delay: 10, Order_hour: 21, Day_of_week: "Sunday",
    },
  },
};

function writeDeliveryFeatures(form, features) {
  for (const [name, value] of Object.entries(features)) {
    form.elements.namedItem(name).value = String(value);
  }
}

function setupDemoProfile(form, select, profiles, indicator, invalidatePrediction) {
  for (const [key, profile] of Object.entries(profiles)) {
    select.add(new Option(profile.label, key));
  }

  function showOverrides() {
    const profile = profiles[select.value];
    const overridden = profile && Object.entries(profile.features).some(([name, value]) => {
      const control = form.elements.namedItem(name);
      return (typeof value === "number" ? control.valueAsNumber : control.value) !== value;
    });
    indicator.textContent = overridden ? "Profile values overridden in Advanced Model Inputs." : "";
  }

  function applyProfile() {
    const profile = profiles[select.value];
    if (profile) writeDeliveryFeatures(form, profile.features);
    showOverrides();
  }

  select.addEventListener("change", () => {
    applyProfile();
    invalidatePrediction();
  });
  form.addEventListener("input", showOverrides);
  form.addEventListener("reset", () => { indicator.textContent = ""; });
  return applyProfile;
}

function setupDeliveryDemo(form, invalidatePrediction) {
  const restaurant = document.getElementById("restaurant-profile");
  const rider = document.getElementById("rider-profile");
  const scenario = document.getElementById("scenario-profile");
  const advanced = document.getElementById("advanced-inputs");
  const applyRestaurant = setupDemoProfile(
    form, restaurant, demoRestaurants, document.getElementById("restaurant-override"), invalidatePrediction,
  );
  const applyRider = setupDemoProfile(
    form, rider, demoRiders, document.getElementById("rider-override"), invalidatePrediction,
  );

  for (const [reference, preset] of Object.entries(demoScenarios)) {
    scenario.add(new Option(reference + " — " + preset.label, reference));
  }
  scenario.addEventListener("change", () => {
    const preset = demoScenarios[scenario.value];
    if (preset) {
      restaurant.value = preset.restaurant;
      rider.value = preset.rider;
      applyRestaurant();
      applyRider();
      writeDeliveryFeatures(form, preset.conditions);
    }
    invalidatePrediction();
  });

  // Reveal invalid advanced fields before the browser tries to focus them.
  form.addEventListener("invalid", (event) => {
    if (advanced.contains(event.target)) advanced.open = true;
  }, true);
  form.addEventListener("reset", () => { advanced.open = false; });
}
