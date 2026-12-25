// Pure date helpers. A function that depends on a timezone uses the one of the browser, with the offset
// that is in effect at that moment, so a day on which the clocks change is right too. The tests can pass
// a fixed offset instead (minutes the viewer is ahead of UTC).

const pad = (n) => String(n).padStart(2, "0");

export function toDateString(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function todayString() {
  return toDateString(new Date());
}

// The IANA name, for example "Europe/Berlin", or undefined when the browser does not know it.
export function viewerZone() {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return zone === "Etc/Unknown" ? undefined : zone;
}

export function shiftDay(dateString, days) {
  const [y, m, d] = dateString.split("-").map(Number);
  return toDateString(new Date(y, m - 1, d + days));
}

// Offset in effect around midday of the given local day (stays correct across DST changes).
export function offsetForDay(dateString) {
  const [y, m, d] = dateString.split("-").map(Number);
  return -new Date(y, m - 1, d, 12).getTimezoneOffset();
}

// A local "YYYY-MM-DD" + "HH:MM" as epoch milliseconds, for a viewer at the given offset.
function localToEpoch(dateString, timeString, offsetMinutes) {
  const [y, m, d] = dateString.split("-").map(Number);
  const [hh, mm] = timeString.split(":").map(Number);
  if (offsetMinutes === undefined) return new Date(y, m - 1, d, hh, mm).getTime();
  return Date.UTC(y, m - 1, d, hh, mm) - offsetMinutes * 60000;
}

export function localToIso(dateString, timeString, offsetMinutes) {
  return new Date(localToEpoch(dateString, timeString, offsetMinutes)).toISOString();
}

export function isoToLocalParts(iso, offsetMinutes = -new Date(iso).getTimezoneOffset()) {
  const shifted = new Date(new Date(iso).getTime() + offsetMinutes * 60000);
  const hours = shifted.getUTCHours();
  const minutes = shifted.getUTCMinutes();
  return {
    date: `${shifted.getUTCFullYear()}-${pad(shifted.getUTCMonth() + 1)}-${pad(shifted.getUTCDate())}`,
    time: `${pad(hours)}:${pad(minutes)}`,
  };
}

export function formatRange(startIso, endIso, offsetMinutes) {
  const start = isoToLocalParts(startIso, offsetMinutes).time;
  const end = isoToLocalParts(endIso, offsetMinutes).time;
  return `${start} to ${end}`;
}

// Minutes on the wall clock from the midnight that starts the given local day. Negative on the day before.
function wallClockMinutes(iso, dateString, offsetMinutes) {
  const local = isoToLocalParts(iso, offsetMinutes);
  const days = (Date.parse(local.date) - Date.parse(dateString)) / 86400000;
  const [hh, mm] = local.time.split(":").map(Number);
  return days * 1440 + hh * 60 + mm;
}

// Where a booking sits on a timeline that spans [openHour, closeHour) of the given local day.
// Returns null when it lies completely outside the window.
export function blockPosition(booking, dateString, openHour, closeHour, offsetMinutes) {
  const startMin = wallClockMinutes(booking.start_time, dateString, offsetMinutes);
  const endMin = wallClockMinutes(booking.end_time, dateString, offsetMinutes);
  const windowStart = openHour * 60;
  const windowEnd = closeHour * 60;
  if (endMin <= windowStart || startMin >= windowEnd) return null;

  const visibleStart = Math.max(startMin, windowStart);
  const visibleEnd = Math.min(endMin, windowEnd);
  const span = windowEnd - windowStart;
  return {
    leftPct: ((visibleStart - windowStart) / span) * 100,
    widthPct: ((visibleEnd - visibleStart) / span) * 100,
    clippedStart: startMin < windowStart,
    clippedEnd: endMin > windowEnd,
  };
}

export function hourLabels(openHour, closeHour) {
  const labels = [];
  for (let hour = openHour; hour < closeHour; hour += 1) labels.push(`${pad(hour)}:00`);
  return labels;
}

export function formatDayHeading(dateString) {
  const [y, m, d] = dateString.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}
