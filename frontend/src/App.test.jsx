// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import App from "./App";
import { ApiError, api } from "./lib/api";
import { localToIso, shiftDay, todayString } from "./lib/time";

const TODAY = todayString();
const TOMORROW = shiftDay(TODAY, 1);
const ROOM = { id: 1, name: "Lab A", building: "Block 1", capacity: 30, kind: "lab", is_active: true };

const booking = (purpose, day = TODAY, changes = {}) => ({
  id: 7,
  room_id: 1,
  purpose,
  booked_by: "Ana",
  start_time: localToIso(day, "10:00"),
  end_time: localToIso(day, "11:00"),
  status: "confirmed",
  version: 3,
  ...changes,
});

beforeEach(() => {
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.open = true;
  };
  vi.spyOn(api, "info").mockResolvedValue({
    git_sha: "abcdef0", version: "1", environment: "test", day_open_hour: 8, day_close_hour: 20,
  });
  vi.spyOn(api, "listRooms").mockResolvedValue([ROOM]);
  vi.spyOn(api, "stats").mockResolvedValue(null);
  vi.spyOn(api, "listBookings").mockResolvedValue([booking("Chemistry")]);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const shown = (text) => screen.queryAllByText(text, { exact: false }).length > 0;

async function openBooking(text = "Chemistry") {
  render(<App />);
  await waitFor(() => expect(shown(text)).toBe(true));
  fireEvent.click(screen.getByTitle(text, { exact: false }));
}

it("a slow answer for the previous day does not replace the current one", async () => {
  let answerToday;
  api.listBookings.mockImplementation(({ day }) =>
    day === TODAY
      ? new Promise((resolve) => {
          answerToday = resolve;
        })
      : Promise.resolve([booking("Physics", TOMORROW)]),
  );
  render(<App />);
  fireEvent.click(screen.getByLabelText("Next day"));
  await waitFor(() => expect(shown("Physics")).toBe(true));

  await act(async () => answerToday([booking("Chemistry")]));

  expect(shown("Physics")).toBe(true);
  expect(shown("Chemistry")).toBe(false);
});

it("a day that cannot be loaded does not show the bookings of the day before", async () => {
  render(<App />);
  await waitFor(() => expect(shown("Chemistry")).toBe(true));
  api.listBookings.mockRejectedValue(new ApiError("Request failed (503)", 503));

  fireEvent.click(screen.getByLabelText("Next day"));

  await waitFor(() => expect(shown("Request failed (503)")).toBe(true));
  expect(shown("Chemistry")).toBe(false);
  expect(shown("No bookings on this day yet")).toBe(false);
});

it("cancelling ignores what was typed into the form", async () => {
  vi.spyOn(api, "cancelBooking").mockResolvedValue({});
  vi.spyOn(api, "updateBooking");
  await openBooking();
  fireEvent.change(screen.getByLabelText("Purpose"), { target: { value: "Something else" } });
  fireEvent.click(screen.getByText("Cancel booking"));

  await waitFor(() => expect(shown("Booking cancelled")).toBe(true));
  expect(api.cancelBooking).toHaveBeenCalledWith(7);
  expect(api.updateBooking).not.toHaveBeenCalled();
});

it("an edit says which version it was made from, and shows why it was refused", async () => {
  vi.spyOn(api, "updateBooking").mockRejectedValue(new ApiError("Changed by someone else", 409));
  await openBooking();
  fireEvent.click(screen.getByText("Save changes"));

  await waitFor(() => expect(shown("Changed by someone else")).toBe(true));
  expect(api.updateBooking.mock.calls[0][1].version).toBe(3);
});

it("a booking that runs past midnight can be edited", async () => {
  const overnight = booking("Overnight", TODAY, {
    start_time: localToIso(TODAY, "19:00"),
    end_time: localToIso(TOMORROW, "02:00"),
  });
  api.listBookings.mockResolvedValue([overnight]);
  vi.spyOn(api, "updateBooking").mockResolvedValue({});
  await openBooking("Overnight");
  fireEvent.click(screen.getByText("Save changes"));

  await waitFor(() => expect(api.updateBooking).toHaveBeenCalled());
  expect(api.updateBooking.mock.calls[0][1]).toMatchObject({
    start_time: overnight.start_time,
    end_time: overnight.end_time,
  });
});

it("an end before the start is refused without asking the server", async () => {
  vi.spyOn(api, "updateBooking");
  await openBooking();
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "09:00" } });
  fireEvent.click(screen.getByText("Save changes"));
  expect(shown("The end time must be after the start time")).toBe(true);
  expect(api.updateBooking).not.toHaveBeenCalled();
});
