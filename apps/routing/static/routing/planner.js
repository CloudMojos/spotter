"use strict";

const form = document.querySelector("#planner");
const fields = form.elements;
const canvas = document.querySelector("#map");
const statusLine = document.querySelector("#status");
const itinerary = document.querySelector("#itinerary");
const stopsList = document.querySelector("#stops");
const details = document.querySelector("#details");
const mapConfig = JSON.parse(
  document.querySelector("#amazon-map-config").textContent,
);
const routeColor = "#116455";
const scripts = new Map();
let generation = 0;
let controller;
let map;
let focusStop;

function statusMessage(message, error = false) {
  statusLine.textContent = message;
  statusLine.dataset.error = String(error);
}

function clearItinerary() {
  itinerary.hidden = true;
  document.querySelector("#endpoints").textContent = "";
  stopsList.replaceChildren();
  details.replaceChildren();
  document.querySelector("#totals").replaceChildren();
  focusStop = null;
  map?.remove();
  map = null;
  canvas.replaceChildren();
}

function loadScript(url) {
  if (!scripts.has(url)) {
    scripts.set(
      url,
      new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = url;
        script.onload = resolve;
        script.onerror = () => {
          scripts.delete(url);
          script.remove();
          reject(new Error("The map library could not load."));
        };
        document.head.append(script);
      }),
    );
  }
  return scripts.get(url);
}

function descriptionList(list, pairs) {
  for (const [label, value] of pairs) {
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = value;
    list.append(term, description);
  }
}

const format = (value) =>
  Number(value).toLocaleString("en-US", { maximumFractionDigits: 3 });

function selectStop(trip, i) {
  const stop = trip.stops[i];
  const name = document.createElement("strong");
  name.textContent = i + 1 + ". " + stop.name;
  const list = document.createElement("dl");
  descriptionList(list, [
    ["Station OPIS ID", stop.opis_id],
    ["Incoming leg", format(stop.incoming_leg_miles) + " mi"],
    ["Fuel on arrival", format(stop.arrival_fuel_gallons) + " gal"],
    ["Price per US gallon", "$" + stop.price_per_gallon],
    ["Purchase", format(stop.gallons_to_buy) + " gal"],
    ["Cost", "$" + stop.purchase_cost_usd],
  ]);
  details.replaceChildren(name, list);
  if (stop.attribution) {
    details.append(document.createTextNode(stop.attribution));
  }
  [...stopsList.querySelectorAll("button")].forEach((entry, index) =>
    entry.setAttribute("aria-pressed", String(i === index)),
  );
  focusStop?.(stop);
  details.scrollIntoView({ block: "nearest" });
}

function showTrip(trip) {
  document.querySelector("#endpoints").textContent =
    trip.origin.name + " → " + trip.destination.name;
  descriptionList(document.querySelector("#totals"), [
    ["Estimated travel distance", format(trip.road_miles) + " mi"],
    ["Maximum range", format(trip.maximum_range_miles) + " mi"],
    ["Fuel consumed", format(trip.gallons_consumed) + " gal"],
    ["Fuel purchased", format(trip.gallons_purchased) + " gal"],
    ["Fuel remaining", format(trip.fuel_remaining_gallons) + " gal"],
    ["Total spent", "$" + trip.total_cost_usd],
  ]);
  document.querySelector("#stop-heading").textContent = trip.stops.length
    ? "Fuel stops"
    : "No fuel stops needed";
  trip.stops.forEach((stop, i) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = stop.name;
    button.setAttribute("aria-pressed", "false");
    button.onclick = () => selectStop(trip, i);
    item.append(button);
    stopsList.append(item);
  });
  itinerary.hidden = false;
}

async function drawMap(trip, version) {
  if (!mapConfig.key)
    throw new Error("The Amazon Location browser key is missing.");
  await loadScript("https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js");
  if (version !== generation) return;
  const style = new URL(
    `https://maps.geo.${mapConfig.region}.amazonaws.com/v2/styles/Standard/descriptor`,
  );
  style.searchParams.set("key", mapConfig.key);
  map = new maplibregl.Map({
    container: canvas,
    style: style.href,
    center: [-97, 38.5],
    zoom: 4,
  });
  const current = map;
  await new Promise((resolve, reject) => {
    current.once("load", resolve);
    current.once("remove", resolve);
    current.once("error", () =>
      reject(new Error("The Amazon Location map could not load.")),
    );
  });
  if (version !== generation || !trip) return;
  current.addSource("trip", {
    type: "geojson",
    data: { type: "Feature", geometry: trip.geometry },
  });
  current.addLayer({
    id: "trip",
    type: "line",
    source: "trip",
    paint: { "line-color": routeColor, "line-width": 5 },
  });
  const bounds = new maplibregl.LngLatBounds();
  trip.geometry.coordinates.forEach((xy) => bounds.extend(xy));
  trip.stops.forEach((stop, i) => {
    const xy = [stop.longitude, stop.latitude];
    bounds.extend(xy);
    const marker = document.createElement("button");
    marker.type = "button";
    marker.className = "fuel-pin";
    marker.textContent = i + 1;
    marker.setAttribute("aria-label", `Fuel stop ${i + 1}: ${stop.name}`);
    marker.onclick = () => selectStop(trip, i);
    new maplibregl.Marker({ element: marker }).setLngLat(xy).addTo(current);
  });
  focusStop = (stop) =>
    current.easeTo({ center: [stop.longitude, stop.latitude] });
  current.fitBounds(bounds, { padding: 24, maxZoom: 15 });
}

function endpoint(value) {
  const coord =
    /^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$/.exec(
      value,
    );
  return coord ? [Number(coord[1]), Number(coord[2])] : value.trim();
}

function vehicleValidity() {
  const capacity = fields.tank_capacity_gallons;
  const start = fields.starting_fuel_gallons;
  start.placeholder = (capacity.value || "0") + " (full)";
  start.max = capacity.value;
  for (const field of [capacity, fields.mpg]) {
    field.setCustomValidity(
      field.valueAsNumber <= 0 ? "Enter a value greater than zero." : "",
    );
  }
}

async function plan(submit) {
  const version = ++generation;
  controller?.abort();
  controller = new AbortController();
  clearItinerary();
  statusMessage("");
  try {
    if (!submit) {
      await drawMap(null, version);
      return;
    }
    if (!form.reportValidity()) return;
    statusMessage("Finding a route and checking fuel stops…");
    const body = {
      origin: endpoint(fields.origin.value),
      destination: endpoint(fields.destination.value),
      mpg: fields.mpg.value,
      tank_capacity_gallons: fields.tank_capacity_gallons.value,
    };
    if (fields.starting_fuel_gallons.value !== "")
      body.starting_fuel_gallons = fields.starting_fuel_gallons.value;
    const response = await fetch(form.action, {
      method: "POST",
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": fields.csrfmiddlewaretoken.value,
      },
      body: JSON.stringify(body),
    });
    const trip = await response.json();
    if (version !== generation) return;
    if (!response.ok) {
      const errors = Object.entries(trip.errors || {})
        .map(([field, reason]) => field + " — " + reason)
        .join(" ");
      throw new Error(trip.detail || errors || "Route planning failed.");
    }
    showTrip(trip);
    statusMessage("Route found.");
    try {
      await drawMap(trip, version);
    } catch (error) {
      if (version === generation) statusMessage(error.message, true);
    }
  } catch (error) {
    if (version !== generation) return;
    clearItinerary();
    statusMessage(error.message, true);
  }
}

form.addEventListener("input", vehicleValidity);
form.addEventListener("submit", (event) => {
  event.preventDefault();
  plan(true);
});
vehicleValidity();
plan(false);
