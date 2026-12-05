"use strict";
const $ = (selector) => document.querySelector(selector);
const student = $("#student"), day = $("#day"), refresh = $("#refresh");
const cards = $("#slots"), feedback = $("#feedback");
let slots = [], busy = false;

function say(message, error = false) {
  feedback.textContent = message;
  feedback.classList.toggle("error", error);
}

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options });
  let data;
  try { data = await response.json(); }
  catch { throw new Error("The server returned an unreadable response."); }
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed.");
  return data;
}

const dateLabel = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short" });
const timeLabel = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit" });
function text(tag, value, klass) {
  const el = document.createElement(tag);
  el.textContent = value;
  if (klass) el.className = klass;
  return el;
}

function paint() {
  const matching = slots.filter(s => s.starts_at.startsWith(day.value));
  $("#open-count").textContent = matching.filter(s => !s.is_booked).length;
  $("#own-count").textContent = matching.filter(s => s.my_status === "confirmed").length;
  $("#queue-count").textContent = matching.filter(s => s.my_status === "waiting").length;
  cards.replaceChildren();
  if (!matching.length) cards.append(text("p", "No upcoming slots."));
  for (const slot of matching) {
    const mine = slot.my_status === "confirmed", queued = slot.my_status === "waiting";
    const card = text("article", "", "card"), heading = text("div", "", "card-top");
    const time = timeLabel.format(new Date(slot.starts_at));
    const badge = mine ? ["Your booking", "mine"] : queued ? [`Queue #${slot.queue_position}`, "queued"] : slot.is_booked ? ["Taken", "full"] : ["Open", "open"];
    heading.append(text("h3", slot.workstation), text("span", badge[0], "badge " + badge[1]));
    const button = text("button", mine ? "Cancel booking" : queued ? "Leave waitlist" : slot.is_booked ? "Join waitlist" : "Book slot", (mine || queued) ? "secondary" : "");
    button.type = "button";
    button.disabled = busy;
    button.setAttribute("aria-label", `${button.textContent}: ${slot.workstation} at ${time}`);
    button.addEventListener("click", () => mutate(slot));
    const detail = slot.waiting ? `${time} · ${slot.waiting} waiting` : time;
    card.append(heading, text("p", detail), button);
    cards.append(card);
  }
}

function setBusy(value) {
  busy = value;
  student.disabled = day.disabled = refresh.disabled = value;
  for (const button of cards.querySelectorAll("button")) button.disabled = value;
  cards.setAttribute("aria-busy", String(value));
}

async function load() {
  slots = await api("/api/slots?student=" + encodeURIComponent(student.value));
  const previous = day.value;
  const dates = [...new Set(slots.map(s => s.starts_at.slice(0, 10)))];
  day.replaceChildren(...dates.map(d => new Option(dateLabel.format(new Date(d + "T12:00:00")), d)));
  if (dates.includes(previous)) day.value = previous;
  paint();
}

async function reload(message = "Schedule up to date.") {
  if (busy) return;
  setBusy(true);
  try { await load(); say(message); }
  catch (error) { slots = []; paint(); say(error.message + " Try Refresh.", true); }
  finally { setBusy(false); }
}

async function mutate(slot) {
  if (busy) return;
  setBusy(true);
  try {
    const cancel = Boolean(slot.entry_id);
    const path = cancel ? `/api/bookings/${slot.entry_id}/cancel` : "/api/bookings";
    const payload = cancel ? { student: student.value } : { slot_id: slot.id, student: student.value };
    const result = await api(path, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
    });
    const message = cancel
      ? (result.promoted ? "Booking cancelled. The next student was moved off the waitlist." : slot.my_status === "waiting" ? "You left the waitlist." : "Booking cancelled.")
      : result.status === "confirmed" ? "Booking confirmed." : "You joined the waitlist.";
    try { await load(); say(message); }
    catch { slots = []; paint(); say(message + " Use Refresh to reload the schedule.", true); }
  } catch (error) { say(error.message, true); }
  finally { setBusy(false); }
}

student.addEventListener("change", () => reload());
day.addEventListener("change", paint);
refresh.addEventListener("click", () => reload());
reload();
