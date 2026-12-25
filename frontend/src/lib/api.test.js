import { afterEach, expect, it, vi } from "vitest";

import { PAGE_SIZE, api } from "./api";

afterEach(() => vi.unstubAllGlobals());

it("reads every page of a busy day", async () => {
  const total = PAGE_SIZE + 3;
  const fetchMock = vi.fn(async (url) => {
    const params = new URL(url, "http://x").searchParams;
    const from = Number(params.get("offset"));
    const count = Math.min(Number(params.get("limit")), total - from);
    return Response.json(Array.from({ length: count }, (_, i) => ({ id: from + i })));
  });
  vi.stubGlobal("fetch", fetchMock);

  const bookings = await api.listBookings({ day: "2026-10-06", tzOffset: 0 });

  expect(bookings.map((b) => b.id)).toEqual(Array.from({ length: total }, (_, i) => i));
  expect(fetchMock).toHaveBeenCalledTimes(2);
});
