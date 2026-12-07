/* ============================================================
   Weather MCP · frontend logic
   ============================================================ */
"use strict";

/* ── Constants ────────────────────────────────────────────── */
const API = {
  chat: "/api/v1/chat/",
  current: "/api/v1/weather/current/",
  forecast: "/api/v1/weather/forecast/",
  compare: "/api/v1/weather/compare/",
};

const STORAGE = {
  conversations: "weathermcp.conversations.v1",
  activeSession: "weathermcp.activeSession.v1",
  savedCities: "weathermcp.savedCities.v1",
  units: "weathermcp.units.v1",
};

const MAX_CONVERSATIONS = 20;
const MAX_SAVED_CITIES = 12;
const MAX_MESSAGES_PER_CONVERSATION = 40;

/* ── Line-art icons ───────────────────────────────────────── */
const ICON_PATHS = {
  thermometer: '<path d="M10 4a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0z"/><path d="M12 9v6"/>',
  humidity: '<path d="M12 3s6 6.4 6 11a6 6 0 0 1-12 0c0-4.6 6-11 6-11z"/>',
  wind: '<path d="M3 8h11a3 3 0 1 0-3-3"/><path d="M3 12h15a3 3 0 1 1-3 3"/><path d="M3 16h7"/>',
  pressure: '<circle cx="12" cy="12" r="8"/><path d="M12 12l4-4"/><path d="M12 4v2M20 12h-2M12 20v-2M4 12h2"/>',
  clouds: '<path d="M7 18a4 4 0 0 1-.6-7.95A5.5 5.5 0 0 1 17 9.5a3.75 3.75 0 0 1 .5 7.5z"/>',
  pin: '<path d="M12 21s7-6 7-11a7 7 0 0 0-14 0c0 5 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
};

function iconSvg(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`;
}

const CLOUD_PATH = "M40 78a14 14 0 0 1-1.7-27.9A21 21 0 0 1 78 56a13 13 0 0 1-1 22z";

const WEATHER_ART = {
  Clear: `<circle cx="60" cy="60" r="20"/>
    <g stroke-linecap="round"><path d="M60 16v13M60 91v13M16 60h13M91 60h13M29 29l9 9M82 82l9 9M91 29l-9 9M38 82l-9 9"/></g>`,
  Clouds: `<path d="${CLOUD_PATH}"/><path d="M28 92h30" stroke-dasharray="2 6"/>`,
  Rain: `<path d="${CLOUD_PATH}"/><g stroke-linecap="round"><path d="M46 88l-4 9M62 88l-4 9M78 88l-4 9"/></g>`,
  Drizzle: `<path d="${CLOUD_PATH}"/><g stroke-linecap="round"><path d="M48 90l-2 5M62 90l-2 5M76 90l-2 5"/></g>`,
  Thunderstorm: `<path d="${CLOUD_PATH}"/><path d="M62 84l-8 12h8l-4 10 12-14h-8l6-8z"/>`,
  Snow: `<path d="${CLOUD_PATH}"/><g stroke-linecap="round"><path d="M48 88v9M44 90.5l8 4M52 90.5l-8 4"/><path d="M72 88v9M68 90.5l8 4M76 90.5l-8 4"/></g>`,
  Fog: `<g stroke-linecap="round"><path d="M30 46h50M24 59h62M34 72h46M28 85h40"/></g>`,
};

function weatherArt(condition) {
  if (WEATHER_ART[condition]) return WEATHER_ART[condition];
  if (["Mist", "Haze", "Smoke", "Dust", "Sand", "Ash"].includes(condition)) return WEATHER_ART.Fog;
  return WEATHER_ART.Clouds;
}

/* ── State ────────────────────────────────────────────────── */
const state = {
  sessionId: null,
  conversations: [], // [{id, title, updatedAt, messages: [...]}]
  savedCities: [],
  units: "metric",
  forecastDays: 7,
  currentWeather: null,
  currentCity: "",
  busy: false,
};

/* ── Helpers ──────────────────────────────────────────────── */
const $ = (selector, root = document) => root.querySelector(selector);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character]
  ));
}

function round(value, digits = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(digits) : "–";
}

function temp(value, unit = "°C") {
  const number = Number(value);
  return Number.isFinite(number) ? `${Math.round(number)}${unit}` : "–";
}

function unitFrom(weather) {
  return weather?.temperature_unit || "°C";
}

function windUnit(weather) {
  return weather?.wind_speed_unit || "m/s";
}

function compass(degrees) {
  const number = Number(degrees);
  if (!Number.isFinite(number)) return "–";
  const directions = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  return directions[Math.round(number / 22.5) % 16];
}

function localTime(iso) {
  if (!iso || typeof iso !== "string") return "–";
  const time = iso.split("T")[1];
  return time ? time.slice(0, 5) : iso;
}

function shortDate(dateString) {
  const date = new Date(`${dateString}T12:00:00`);
  if (Number.isNaN(date.getTime())) return dateString || "–";
  return date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function shortWeekday(dateString) {
  const date = new Date(`${dateString}T12:00:00`);
  return Number.isNaN(date.getTime())
    ? dateString
    : date.toLocaleDateString(undefined, { weekday: "short" });
}

function clockTime(timestamp) {
  return new Date(timestamp).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

function percent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? `${Math.round(number * 100)}%` : "–";
}

function loadStored(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveStored(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage may be full or blocked; the app still works in memory */
  }
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
  } catch {
    throw new Error("Cannot reach the backend. Is the server still running?");
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    /* non-JSON error body */
  }

  if (!response.ok) {
    const detail = payload?.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((item) => item.msg).filter(Boolean).join(", ")
        : `Request failed (${response.status})`;
    throw new Error(message);
  }
  return payload;
}

/* ── Toast ────────────────────────────────────────────────── */
let toastTimer = null;

function toast(message, type = "info") {
  const element = $("#toast");
  element.textContent = message;
  element.className = `toast${type === "error" ? " toast--error" : ""}`;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 2600);
}

/* ── Sidebar (mobile) ─────────────────────────────────────── */
function openSidebar() {
  $("#sidebar").classList.add("open");
  $("#sidebar-backdrop").hidden = false;
}

function closeSidebar() {
  $("#sidebar").classList.remove("open");
  $("#sidebar-backdrop").hidden = true;
}

/* ── Conversations ───────────────────────────────────────── */
function newSessionId() {
  return `session-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function activeConversation() {
  return state.conversations.find((conversation) => conversation.id === state.sessionId) || null;
}

function ensureConversation() {
  let conversation = activeConversation();
  if (!conversation) {
    conversation = {
      id: state.sessionId,
      title: "New conversation",
      updatedAt: Date.now(),
      messages: [],
    };
    state.conversations.unshift(conversation);
    state.conversations = state.conversations.slice(0, MAX_CONVERSATIONS);
  }
  return conversation;
}

function persistConversations() {
  saveStored(STORAGE.conversations, state.conversations);
  saveStored(STORAGE.activeSession, state.sessionId);
}

function updateSessionLabel() {
  const conversation = activeConversation();
  $("#chat-session-label").textContent = conversation && conversation.messages.length
    ? conversation.title
    : "New conversation";
}

function renderConversations() {
  const list = $("#conversation-list");
  if (!state.conversations.length) {
    list.innerHTML = '<li class="empty-list-note">No conversations yet</li>';
    return;
  }
  list.innerHTML = state.conversations.map((conversation) => `
    <li class="conversation-item ${conversation.id === state.sessionId ? "active" : ""}" data-id="${escapeHtml(conversation.id)}">
      <button class="conversation-open" type="button" data-action="open">
        <span class="conversation-title">${escapeHtml(conversation.title)}</span>
      </button>
      <button class="icon-btn" type="button" data-action="delete" aria-label="Delete conversation" title="Delete">✕</button>
    </li>`).join("");
}

function openConversation(id) {
  const conversation = state.conversations.find((item) => item.id === id);
  if (!conversation) return;
  state.sessionId = id;
  saveStored(STORAGE.activeSession, id);
  renderConversations();
  renderChatMessages();
  updateSessionLabel();
  closeSidebar();
}

function deleteConversation(id) {
  state.conversations = state.conversations.filter((conversation) => conversation.id !== id);
  if (state.sessionId === id) {
    state.sessionId = newSessionId();
  }
  persistConversations();
  renderConversations();
  renderChatMessages();
  updateSessionLabel();
}

function startNewChat() {
  state.sessionId = newSessionId();
  saveStored(STORAGE.activeSession, state.sessionId);
  renderConversations();
  renderChatMessages();
  updateSessionLabel();
  closeSidebar();
  $("#chat-input").focus();
}

/* ── Chat rendering ──────────────────────────────────────── */
function inlineMarkdown(text) {
  return text
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
}

function markdownToHtml(source) {
  const lines = escapeHtml(source).split(/\r?\n/);
  const html = [];
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    html.push(`<p>${paragraph.map(inlineMarkdown).join("<br>")}</p>`);
    paragraph = [];
  };
  const closeList = () => {
    if (!list) return;
    html.push(`</${list}>`);
    list = null;
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      flushParagraph();
      closeList();
      continue;
    }
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (bullet || numbered) {
      flushParagraph();
      const kind = bullet ? "ul" : "ol";
      if (list !== kind) {
        closeList();
        html.push(`<${kind}>`);
        list = kind;
      }
      html.push(`<li>${inlineMarkdown((bullet || numbered)[1])}</li>`);
      continue;
    }
    closeList();
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      flushParagraph();
      html.push(`<p class="md-heading">${inlineMarkdown(heading[1])}</p>`);
      continue;
    }
    paragraph.push(line);
  }
  flushParagraph();
  closeList();
  return html.join("");
}

function messageHtml(message) {
  const isUser = message.role === "user";
  const isError = message.role === "error";
  const roleClass = isUser ? "message--user" : isError ? "message--error" : "message--assistant";
  const author = isUser ? "You" : isError ? "Error" : "Weather MCP";
  const weather = Array.isArray(message.weatherData) && message.weatherData.length
    ? `<div class="chat-weather">${message.weatherData.map(chatWeatherBlock).join("")}</div>`
    : "";
  const avatar = isUser
    ? ""
    : `<span class="message-avatar" aria-hidden="true">${isError ? "!" : "W"}</span>`;
  const body = isUser || isError ? escapeHtml(message.content) : markdownToHtml(message.content);
  return `
    <div class="message ${roleClass}">
      ${avatar}
      <div class="message-content">
        <div class="message-bubble">${body}</div>
        ${weather}
        <span class="message-meta">${author} · ${clockTime(message.at || Date.now())}</span>
      </div>
    </div>`;
}

function chatWeatherBlock(item) {
  const result = item?.result || {};
  if (result.success === false) return "";
  const data = result.data;
  if (result.type === "current") return miniCurrent(data);
  if (result.type === "comparison") return miniComparison(data);
  if (result.type === "forecast") return miniForecast(data);
  if (result.type === "location") {
    return `<div class="mini-weather">
      <div class="mini-weather-head">Location · ${escapeHtml(data?.city || "Unknown")} <span class="muted">${escapeHtml(data?.country || "")}</span></div>
      <div class="mini-weather-body"><span>Lat ${round(data?.latitude, 3)}</span><span>Lon ${round(data?.longitude, 3)}</span></div>
    </div>`;
  }
  return "";
}

function miniCurrent(data) {
  if (!data) return "";
  return `<div class="mini-weather">
    <div class="mini-weather-head">
      <span>${escapeHtml(data.city || "City")}${data.country ? `, ${escapeHtml(data.country)}` : ""}</span>
      <span class="muted">${escapeHtml(data.description || "")}</span>
    </div>
    <div class="mini-weather-body">
      <strong>${temp(data.temperature, unitFrom(data))}</strong>
      <span>Feels ${temp(data.feels_like, unitFrom(data))}</span>
      <span>Humidity ${round(data.humidity)}%</span>
      <span>Wind ${round(data.wind_speed, 1)} ${windUnit(data)}</span>
    </div>
  </div>`;
}

function miniComparison(rows) {
  if (!Array.isArray(rows) || !rows.length) return "";
  const body = rows.map((row) => row.success === false
    ? `<tr><td class="cell-strong">${escapeHtml(row.city)}</td><td colspan="4" class="cell-muted">${escapeHtml(row.error || "Unavailable")}</td></tr>`
    : `<tr>
        <td class="cell-strong">${escapeHtml(row.city || "–")}</td>
        <td><span class="temp-pill">${temp(row.temperature, unitFrom(row))}</span></td>
        <td>${escapeHtml(row.description || "–")}</td>
        <td>${round(row.humidity)}%</td>
        <td>${round(row.wind_speed, 1)} ${windUnit(row)}</td>
      </tr>`).join("");
  return `<div class="mini-weather">
    <div class="mini-weather-head">City comparison</div>
    <div class="table-wrap">
      <table class="mini-table">
        <thead><tr><th>City</th><th>Temp</th><th>Condition</th><th>Humidity</th><th>Wind</th></tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  </div>`;
}

function miniForecast(data) {
  const daily = data?.daily || [];
  if (!daily.length) return "";
  const unit = data.temperature_unit || "°C";
  const body = daily.map((day) => `<tr>
      <td class="cell-strong">${shortDate(day.date)}</td>
      <td><span class="temp-pill">${temp(day.temp_max, unit)} / ${temp(day.temp_min, unit)}</span></td>
      <td>${escapeHtml(day.description || "–")}</td>
      <td><span class="rain-pill">${percent(day.rain_probability_max)}</span></td>
    </tr>`).join("");
  return `<div class="mini-weather">
    <div class="mini-weather-head">Forecast · ${escapeHtml(data.city || "City")} <span class="muted">${daily.length} days</span></div>
    <div class="table-wrap">
      <table class="mini-table">
        <thead><tr><th>Day</th><th>High / Low</th><th>Condition</th><th>Rain</th></tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>
    ${data.note ? `<p class="tool-note">${escapeHtml(data.note)}</p>` : ""}
  </div>`;
}

function renderChatMessages() {
  const container = $("#chat-messages");
  const conversation = activeConversation();
  const messages = conversation?.messages || [];
  if (!messages.length) {
    container.innerHTML = `<div class="chat-empty">
      <span class="empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M4 5h16v11H9l-5 4z"/></svg></span>
      <p>Ask me about current weather, forecasts, or compare cities. I call live MCP weather tools before answering.</p>
    </div>`;
    return;
  }
  container.innerHTML = messages.map(messageHtml).join("");
  container.scrollTop = container.scrollHeight;
}

function appendTyping() {
  const container = $("#chat-messages");
  const empty = container.querySelector(".chat-empty");
  if (empty) empty.remove();
  const wrapper = document.createElement("div");
  wrapper.className = "message message--assistant";
  wrapper.id = "typing-indicator";
  wrapper.innerHTML = `<span class="message-avatar" aria-hidden="true">W</span><div class="typing" aria-label="Assistant is typing"><span></span><span></span><span></span></div>`;
  container.appendChild(wrapper);
  container.scrollTop = container.scrollHeight;
}

function removeTyping() {
  $("#typing-indicator")?.remove();
}

function setBusy(isBusy) {
  state.busy = isBusy;
  $("#send-btn").disabled = isBusy;
  $("#chat-input").setAttribute("aria-busy", String(isBusy));
}

/* ── Chat actions ────────────────────────────────────────── */
async function sendMessage(text) {
  const message = (text ?? "").trim();
  if (!message || state.busy) return;

  const conversation = ensureConversation();
  if (conversation.title === "New conversation") {
    conversation.title = message.length > 42 ? `${message.slice(0, 42)}…` : message;
  }
  conversation.messages.push({ role: "user", content: message, at: Date.now() });
  conversation.updatedAt = Date.now();
  trimMessages(conversation);
  persistConversations();
  renderConversations();
  renderChatMessages();
  updateSessionLabel();

  const input = $("#chat-input");
  input.value = "";
  autoResizeInput();

  setBusy(true);
  appendTyping();

  try {
    const data = await api(API.chat, {
      method: "POST",
      body: JSON.stringify({
        session_id: state.sessionId,
        message,
        units: state.units,
      }),
    });
    removeTyping();
    conversation.messages.push({
      role: "assistant",
      content: data.answer || "No answer.",
      weatherData: data.weather_data || [],
      toolCalls: data.tool_calls || [],
      at: Date.now(),
    });
    conversation.updatedAt = Date.now();
    trimMessages(conversation);
    persistConversations();
    renderChatMessages();
    renderWeatherFromChat(data.weather_data || []);
  } catch (error) {
    removeTyping();
    conversation.messages.push({ role: "error", content: error.message, at: Date.now() });
    trimMessages(conversation);
    persistConversations();
    renderChatMessages();
  } finally {
    setBusy(false);
    input.focus();
  }
}

function trimMessages(conversation) {
  if (conversation.messages.length > MAX_MESSAGES_PER_CONVERSATION) {
    conversation.messages = conversation.messages.slice(-MAX_MESSAGES_PER_CONVERSATION);
  }
}

/* ── Weather rendering ──────────────────────────────────── */
function renderCurrent(weather) {
  const card = $("#current-card");
  card.hidden = false;
  document.body.dataset.condition = weather.condition || "Clouds";
  const unit = unitFrom(weather);
  card.innerHTML = `
    <div class="current-top">
      <div class="current-city">
        <h2>${escapeHtml(weather.city || "Unknown city")}${weather.country ? `, ${escapeHtml(weather.country)}` : ""}</h2>
        <p>Updated ${localTime(weather.observed_at)} local time</p>
      </div>
      <div class="current-icon" aria-hidden="true"><svg viewBox="0 0 120 120" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${weatherArt(weather.condition)}</svg></div>
    </div>
    <div class="current-main">
      <div class="current-temp">${temp(weather.temperature, unit)}</div>
      <div class="current-condition">
        <span>${escapeHtml(weather.description || "No description")}</span>
        <small>Feels like ${temp(weather.feels_like, unit)} · Min ${temp(weather.temp_min, unit)} · Max ${temp(weather.temp_max, unit)}</small>
      </div>
    </div>
    <div class="current-meta">
      <span>Sunrise ${localTime(weather.sunrise)}</span>
      <span>Sunset ${localTime(weather.sunset)}</span>
      <span>${round(weather.coordinates?.latitude, 3)}, ${round(weather.coordinates?.longitude, 3)}</span>
    </div>`;
  renderMetrics(weather);
  $("#welcome-card").hidden = true;
  $("#empty-card").hidden = true;
}

function renderMetrics(weather) {
  const container = $("#metrics-grid");
  const humidity = Math.max(0, Math.min(100, Number(weather.humidity) || 0));
  const clouds = Math.max(0, Math.min(100, Number(weather.clouds) || 0));
  const windDegrees = Number(weather.wind_direction);
  const metrics = [
    [iconSvg("thermometer"), "Feels like", temp(weather.feels_like, unitFrom(weather))],
    [iconSvg("humidity"), "Humidity", `${round(weather.humidity)}<small>%</small><span class="meter"><span style="width:${humidity}%"></span></span>`],
    [iconSvg("wind"), "Wind", `${round(weather.wind_speed, 1)}<small> ${windUnit(weather)} ${compass(weather.wind_direction)}</small>${Number.isFinite(windDegrees) ? `<span class="wind-arrow" style="transform: rotate(${windDegrees}deg)" title="Wind from ${compass(weather.wind_direction)}">↑</span>` : ""}`],
    [iconSvg("pressure"), "Pressure", `${round(weather.pressure)}<small> hPa</small>`],
    [iconSvg("clouds"), "Clouds", `${round(weather.clouds)}<small>%</small><span class="meter meter--ink"><span style="width:${clouds}%"></span></span>`],
    [iconSvg("pin"), "Coordinates", `<small>${round(weather.coordinates?.latitude, 2)}, ${round(weather.coordinates?.longitude, 2)}</small>`],
  ];
  container.innerHTML = metrics.map(([icon, label, value]) => `
    <div class="metric">
      <span class="metric-label">${icon} ${label}</span>
      <span class="metric-value">${value}</span>
    </div>`).join("");
  container.hidden = false;
}

function renderForecast(data) {
  const card = $("#forecast-card");
  card.hidden = false;
  const daily = data.daily || [];
  const unit = data.temperature_unit || "°C";
  $("#forecast-subtitle").textContent = [data.city, `${daily.length} days`].filter(Boolean).join(" · ");
  renderForecastChart(daily, unit);

  const body = daily.map((day) => `
    <tr>
      <td class="cell-strong">${shortDate(day.date)}</td>
      <td>${escapeHtml(day.description || "–")}</td>
      <td><span class="temp-pill">${temp(day.temp_max, unit)} / ${temp(day.temp_min, unit)}</span></td>
      <td class="range-cell">${rangeBar(day, daily, unit)}</td>
      <td>${round(day.humidity_avg)}%</td>
      <td>${round(day.wind_speed_avg, 1)} ${data.wind_speed_unit || "m/s"}</td>
      <td><span class="rain-pill">${percent(day.rain_probability_max)}</span></td>
    </tr>`).join("");

  $("#forecast-table").innerHTML = `
    <table>
      <thead><tr><th>Day</th><th>Condition</th><th>High / Low</th><th>Range</th><th>Humidity</th><th>Wind</th><th>Rain</th></tr></thead>
      <tbody>${body || '<tr><td colspan="7" class="cell-muted">No forecast data available.</td></tr>'}</tbody>
    </table>
    ${data.note ? `<p class="tool-note">${escapeHtml(data.note)}</p>` : ""}`;
}

function rangeBar(day, daily, unit) {
  const values = daily.flatMap((item) => [Number(item.temp_min), Number(item.temp_max)]).filter(Number.isFinite);
  const low = Number(day.temp_min);
  const high = Number(day.temp_max);
  if (!values.length || !Number.isFinite(low) || !Number.isFinite(high)) return "–";
  const min = Math.min(...values);
  const spread = Math.max(Math.max(...values) - min, 1);
  const left = ((low - min) / spread) * 100;
  const width = Math.max(((high - low) / spread) * 100, 5);
  return `<span class="range-track" title="${Math.round(low)} – ${Math.round(high)}${unit}">
      <span class="range-fill" style="left:${left.toFixed(1)}%; width:${width.toFixed(1)}%"></span>
    </span>`;
}

function renderForecastChart(daily, unit) {
  const svg = $("#forecast-chart");
  const rows = (daily || []).filter((day) =>
    Number.isFinite(Number(day.temp_max)) || Number.isFinite(Number(day.temp_min)));
  if (!rows.length) {
    svg.innerHTML = "";
    return;
  }

  const width = 640;
  const height = 190;
  const pad = { top: 24, right: 18, bottom: 34, left: 40 };
  const values = rows.flatMap((day) => [Number(day.temp_max), Number(day.temp_min)]).filter(Number.isFinite);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = Math.max(max - min, 1);
  const innerWidth = width - pad.left - pad.right;
  const innerHeight = height - pad.top - pad.bottom;

  const x = (index) => pad.left + (rows.length === 1 ? innerWidth / 2 : (index * innerWidth) / (rows.length - 1));
  const y = (value) => pad.top + (1 - (value - min) / spread) * innerHeight;

  const points = (key) => rows
    .map((day, index) => Number.isFinite(Number(day[key])) ? [x(index), y(Number(day[key]))] : null)
    .filter(Boolean);
  const polyline = (list) => list.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" ");

  const grid = [0, 0.5, 1].map((fraction) => {
    const value = min + fraction * spread;
    const gy = y(value);
    return `<line x1="${pad.left}" y1="${gy}" x2="${width - pad.right}" y2="${gy}" stroke="#d8d0c0" stroke-width="1" stroke-dasharray="4 4"/>
      <text x="${pad.left - 8}" y="${gy + 4}" text-anchor="end" font-size="10" fill="#6b7680">${Math.round(value)}${unit}</text>`;
  }).join("");

  const labels = rows.map((day, index) => `
    <text x="${x(index)}" y="${height - 10}" text-anchor="middle" font-size="10" fill="#6b7680">${shortWeekday(day.date)}</text>`).join("");

  const dots = rows.map((day, index) => [
    Number.isFinite(Number(day.temp_max)) ? `<circle cx="${x(index)}" cy="${y(Number(day.temp_max))}" r="3.5" fill="#131a20"/>` : "",
    Number.isFinite(Number(day.temp_min)) ? `<circle cx="${x(index)}" cy="${y(Number(day.temp_min))}" r="3.5" fill="#1f6fd0"/>` : "",
  ].join("")).join("");

  const legend = `<g font-size="10" fill="#6b7680">
    <line x1="${width - 150}" y1="10" x2="${width - 138}" y2="10" stroke="#131a20" stroke-width="3"/>
    <text x="${width - 134}" y="13">High</text>
    <line x1="${width - 92}" y1="10" x2="${width - 80}" y2="10" stroke="#1f6fd0" stroke-width="3"/>
    <text x="${width - 76}" y="13">Low</text>
  </g>`;

  const baseline = pad.top + innerHeight;
  const highPoints = points("temp_max");
  const areaFill = highPoints.length > 1
    ? `<polygon points="${polyline(highPoints)} ${highPoints[highPoints.length - 1][0].toFixed(1)},${baseline} ${highPoints[0][0].toFixed(1)},${baseline}" fill="url(#forecast-area)"/>`
    : "";
  const defs = `<defs>
    <linearGradient id="forecast-area" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#131a20" stop-opacity="0.15"/>
      <stop offset="100%" stop-color="#131a20" stop-opacity="0"/>
    </linearGradient>
  </defs>`;

  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.innerHTML = `${defs}${grid}${areaFill}
    <polyline points="${polyline(highPoints)}" fill="none" stroke="#131a20" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
    <polyline points="${polyline(points("temp_min"))}" fill="none" stroke="#1f6fd0" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
    ${dots}${labels}${legend}`;
}

function renderComparison(rows) {
  const card = $("#comparison-card");
  if (!Array.isArray(rows) || !rows.length) {
    card.hidden = true;
    return;
  }
  card.hidden = false;
  const temperatures = rows
    .filter((row) => row.success !== false && Number.isFinite(Number(row.temperature)))
    .map((row) => Number(row.temperature));
  const hottest = temperatures.length > 1 ? Math.max(...temperatures) : null;

  const body = rows.map((row) => {
    if (row.success === false) {
      return `<tr><td class="cell-strong">${escapeHtml(row.city)}</td><td colspan="5" class="cell-muted">${escapeHtml(row.error || "Unavailable")}</td></tr>`;
    }
    const isHottest = hottest !== null && Number(row.temperature) === hottest;
    return `<tr class="${isHottest ? "is-hottest" : ""}">
        <td class="cell-strong">${escapeHtml(row.city || "–")}${row.country ? `, ${escapeHtml(row.country)}` : ""}${isHottest ? '<span class="hot-tag">Hottest</span>' : ""}</td>
        <td><span class="temp-pill">${temp(row.temperature, unitFrom(row))}</span></td>
        <td>${temp(row.feels_like, unitFrom(row))}</td>
        <td>${escapeHtml(row.description || "–")}</td>
        <td>${round(row.humidity)}%</td>
        <td>${round(row.wind_speed, 1)} ${windUnit(row)}</td>
      </tr>`;
  }).join("");

  $("#comparison-table").innerHTML = `<table>
    <thead><tr><th>City</th><th>Temp</th><th>Feels</th><th>Condition</th><th>Humidity</th><th>Wind</th></tr></thead>
    <tbody>${body}</tbody>
  </table>`;
}

function renderWeatherFromChat(weatherData) {
  for (const item of weatherData) {
    const result = item?.result || {};
    if (result.success === false || !result.data) continue;
    if (result.type === "current") {
      state.currentWeather = result.data;
      renderCurrent(result.data);
    } else if (result.type === "forecast") {
      renderForecast(result.data);
    } else if (result.type === "comparison") {
      renderComparison(result.data);
    }
  }
}

/* ── Weather loading ────────────────────────────────────── */
function setWeatherLoading() {
  $("#weather-error").hidden = true;
  $("#current-card").hidden = false;
  $("#current-card").innerHTML = '<div class="skeleton skeleton-current"></div>';
  $("#metrics-grid").hidden = false;
  $("#metrics-grid").innerHTML = Array.from({ length: 6 }, () => '<div class="skeleton skeleton-metric"></div>').join("");
  $("#forecast-subtitle").textContent = "Loading…";
}

function showWeatherError(message) {
  const element = $("#weather-error");
  element.textContent = message;
  element.hidden = false;
  if (!state.currentWeather) {
    $("#current-card").hidden = true;
    $("#metrics-grid").hidden = true;
    $("#forecast-card").hidden = true;
    $("#empty-card").hidden = false;
  }
}

async function searchCity(city) {
  const query = (city || "").trim();
  if (!query) return;
  state.currentCity = query;
  $("#city-search-input").value = query;
  setWeatherLoading();

  const [currentResult, forecastResult] = await Promise.allSettled([
    api(`${API.current}?city=${encodeURIComponent(query)}&units=${state.units}`),
    api(`${API.forecast}?city=${encodeURIComponent(query)}&days=${state.forecastDays}&units=${state.units}`),
  ]);

  const errors = [];
  if (currentResult.status === "fulfilled") {
    state.currentWeather = currentResult.value.weather;
    renderCurrent(currentResult.value.weather);
  } else {
    errors.push(currentResult.reason.message);
    if (state.currentWeather) {
      renderCurrent(state.currentWeather);
    } else {
      $("#current-card").hidden = true;
      $("#metrics-grid").hidden = true;
    }
  }

  if (forecastResult.status === "fulfilled") {
    renderForecast(forecastResult.value.forecast);
  } else {
    errors.push(forecastResult.reason.message);
    $("#forecast-card").hidden = true;
  }

  if (state.currentWeather) {
    $("#empty-card").hidden = true;
    $("#welcome-card").hidden = true;
  }
  if (errors.length) showWeatherError(errors.join(" "));
}

/* ── Saved cities ──────────────────────────────────────── */
function renderSavedCities() {
  const list = $("#saved-city-list");
  if (!state.savedCities.length) {
    list.innerHTML = '<li class="empty-list-note">No saved cities</li>';
    return;
  }
  list.innerHTML = state.savedCities.map((city) => `
    <li class="saved-city" data-city="${escapeHtml(city)}">
      <button class="saved-city-open" type="button" data-action="open">${escapeHtml(city)}</button>
      <button class="icon-btn" type="button" data-action="remove" aria-label="Remove ${escapeHtml(city)}" title="Remove">✕</button>
    </li>`).join("");
}

function saveCity(city) {
  const name = (city || "").trim();
  if (!name) return;
  if (state.savedCities.some((saved) => saved.toLowerCase() === name.toLowerCase())) {
    toast(`${name} is already saved`);
    return;
  }
  state.savedCities.unshift(name);
  state.savedCities = state.savedCities.slice(0, MAX_SAVED_CITIES);
  saveStored(STORAGE.savedCities, state.savedCities);
  renderSavedCities();
  toast(`Saved ${name}`);
}

/* ── Chat input ────────────────────────────────────────── */
function autoResizeInput() {
  const input = $("#chat-input");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
}

/* ── Init / events ─────────────────────────────────────── */
function init() {
  state.units = loadStored(STORAGE.units, "metric");
  state.savedCities = loadStored(STORAGE.savedCities, []);
  state.conversations = loadStored(STORAGE.conversations, []);
  const activeSession = loadStored(STORAGE.activeSession, null);
  state.sessionId = activeSession && state.conversations.some((conversation) => conversation.id === activeSession)
    ? activeSession
    : newSessionId();

  $("#units-select").value = state.units;
  $("#forecast-days").value = String(state.forecastDays);

  renderConversations();
  renderSavedCities();
  renderChatMessages();
  updateSessionLabel();

  // Sidebar
  $("#new-chat-btn").addEventListener("click", startNewChat);
  $("#menu-btn").addEventListener("click", openSidebar);
  $("#sidebar-close").addEventListener("click", closeSidebar);
  $("#sidebar-backdrop").addEventListener("click", closeSidebar);

  $("#conversation-list").addEventListener("click", (event) => {
    const item = event.target.closest(".conversation-item");
    if (!item) return;
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "delete") deleteConversation(item.dataset.id);
    else openConversation(item.dataset.id);
  });

  // Saved cities
  $("#saved-city-list").addEventListener("click", (event) => {
    const item = event.target.closest(".saved-city");
    if (!item) return;
    const city = item.dataset.city;
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "remove") {
      state.savedCities = state.savedCities.filter((saved) => saved !== city);
      saveStored(STORAGE.savedCities, state.savedCities);
      renderSavedCities();
    } else {
      searchCity(city);
    }
  });

  $("#add-city-btn").addEventListener("click", () => {
    if (state.currentWeather?.city) saveCity(state.currentWeather.city);
    else toast("Search a city first", "error");
  });

  // Settings
  $("#units-select").addEventListener("change", (event) => {
    state.units = event.target.value;
    saveStored(STORAGE.units, state.units);
    if (state.currentCity) searchCity(state.currentCity);
    toast(`Units: ${state.units}`);
  });

  $("#forecast-days").addEventListener("change", (event) => {
    state.forecastDays = Number(event.target.value) || 3;
    if (state.currentCity) searchCity(state.currentCity);
  });

  $("#clear-data-btn").addEventListener("click", () => {
    if (!window.confirm("Clear conversations, saved cities and settings from this browser?")) return;
    Object.values(STORAGE).forEach((key) => localStorage.removeItem(key));
    window.location.reload();
  });

  // City search
  $("#city-search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    searchCity($("#city-search-input").value);
  });

  // Chat
  $("#chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage($("#chat-input").value);
  });

  $("#chat-input").addEventListener("input", autoResizeInput);
  $("#chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      $("#chat-form").requestSubmit();
    }
  });

  $("#suggestions").addEventListener("click", (event) => {
    const chip = event.target.closest(".chip");
    if (chip) sendMessage(chip.dataset.prompt);
  });
}

document.addEventListener("DOMContentLoaded", init);
